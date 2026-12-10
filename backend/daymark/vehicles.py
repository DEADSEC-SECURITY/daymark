"""Profile-scoped vehicles and their recorded values."""

import re
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import and_, select

from .db import MANUAL_SOURCE, Account, BalanceSnapshot, Vehicle, now
from .manual_accounts import MAX_ACCOUNT_BALANCE, manual_item, valid_date
from .security import lock_owned_profile, require_profile
from .vehicle_provider import carapi_key, decode_vin, lookup_plate, market_preview, vehicle_availability

PREFIX = "/api/profiles/{profile_id}/vehicles"
VIN_PATTERN = r"[A-HJ-NPR-Z0-9]{17}"
US_REGIONS = frozenset("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())


class VehicleSpecs(BaseModel):
    country: Literal["US", "PT"]
    year: int = Field(strict=True, ge=1900, le=2100)
    make: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    model: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    odometer: int | None = Field(default=None, strict=True, ge=0, le=1_000_000)
    odometer_unit: Literal["km", "mi"] = "mi"
    fuel: Literal["petrol", "diesel", "electric", "hybrid", "lpg", "cng", "hydrogen"] | None = None


class VehicleDetails(VehicleSpecs):
    trim: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""
    condition: Literal["", "excellent", "good", "fair", "poor"] = ""
    loan_id: str | None = Field(default=None, max_length=36)


class VehicleCreate(VehicleDetails):
    request_id: UUID
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    date: date
    amount: int = Field(strict=True, ge=0, le=MAX_ACCOUNT_BALANCE)


class ValueUpdate(BaseModel):
    date: date
    amount: int = Field(strict=True, ge=0, le=MAX_ACCOUNT_BALANCE)


class Sale(BaseModel):
    date: date


class VinInput(BaseModel):
    vin: str = Field(max_length=24)


class PlateInput(BaseModel):
    plate: str = Field(max_length=20)
    state: str = Field(max_length=2)


def vehicle_rows(profile_id):
    return select(Vehicle, Account).join(Account, and_(Vehicle.account_id == Account.id,
                                                      Vehicle.profile_id == Account.profile_id)).where(Vehicle.profile_id == profile_id)


def get_vehicle(db, profile_id, account_id):
    row = db.execute(vehicle_rows(profile_id).where(Vehicle.account_id == account_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Vehicle not found.")
    return row


def value_day(db, vehicle, *, first=False):
    ordering = BalanceSnapshot.date.asc() if first else BalanceSnapshot.date.desc()
    return db.scalar(select(BalanceSnapshot.date).where(
        BalanceSnapshot.profile_id == vehicle.profile_id, BalanceSnapshot.account_id == vehicle.account_id,
    ).order_by(ordering).limit(1))


def vehicle_json(db, vehicle, account):
    loan = db.get(Account, vehicle.loan_id) if vehicle.loan_id else None
    equity = None
    if (loan and loan.profile_id == account.profile_id and loan.kind == "loan" and vehicle.sold_on is None
            and loan.currency == account.currency and loan.balance is not None):
        equity = account.balance - loan.balance
    return {"id": account.id, "name": account.nickname or account.name, "currency": account.currency,
            "amount": account.balance, "valuedOn": value_day(db, vehicle), "source": "manual",
            "country": vehicle.country, "year": vehicle.year, "make": vehicle.make, "model": vehicle.model,
            "trim": vehicle.trim, "condition": vehicle.condition, "fuel": vehicle.fuel,
            "odometer": vehicle.odometer, "odometerUnit": vehicle.odometer_unit,
            "loanId": vehicle.loan_id, "equity": equity, "soldOn": vehicle.sold_on}


def list_vehicles(db, profile_id):
    return [vehicle_json(db, row, account) for row, account in db.execute(
        vehicle_rows(profile_id).order_by(Account.name, Account.id))]


def validate_specs(body):
    if body.year > now().year + 1:
        raise HTTPException(422, "Enter a valid model year.")


def validate_loan(db, profile_id, loan_id):
    if loan_id and db.scalar(select(Account.id).where(
        Account.id == loan_id, Account.profile_id == profile_id, Account.kind == "loan",
    )) is None:
        raise HTTPException(422, "Choose an existing loan from this profile.")


def write_value(db, account, day, amount):
    key = (account.profile_id, account.id, day)
    snap = db.get(BalanceSnapshot, key)
    if snap is None:
        db.add(BalanceSnapshot(profile_id=account.profile_id, account_id=account.id, date=day,
                               balance=amount, currency=account.currency, source=MANUAL_SOURCE))
    else:
        snap.balance = amount


def mount_vehicles(app, Database, ReadUser, WriteUser, settings):
    @app.get(PREFIX)
    def vehicles(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id)
        return list_vehicles(db, profile_id)

    @app.get(PREFIX + "/availability")
    def availability(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return vehicle_availability(db, settings)

    @app.post(PREFIX + "/decode")
    def vin_lookup(profile_id: str, body: VinInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True)
        if not vehicle_availability(db, settings)["vinLookup"]:
            raise HTTPException(409, "VIN lookup is disabled.")
        vin = body.vin.strip().upper()
        if not re.fullmatch(VIN_PATTERN, vin):
            raise HTTPException(422, "Enter a valid 17-character VIN.")
        return decode_vin(vin)

    @app.post(PREFIX + "/plate")
    def plate_decode(profile_id: str, body: PlateInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True)
        options = vehicle_availability(db, settings)
        if not options["plateLookup"] or not options["vinLookup"]:
            raise HTTPException(409, "Plate lookup or VIN decoding is disabled.")
        state, plate = body.state.upper(), re.sub(r"[ -]", "", body.plate.upper())
        if state not in US_REGIONS or not re.fullmatch(r"[A-Z0-9]{1,10}", plate):
            raise HTTPException(422, "Enter a U.S. plate and its two-letter registration state.")
        vin = lookup_plate(db, carapi_key(db, settings), plate, state)
        if not isinstance(vin, str) or not re.fullmatch(VIN_PATTERN, vin):
            raise HTTPException(404, "No VIN was found for that plate and state.")
        return decode_vin(vin)

    @app.post(PREFIX + "/estimate")
    def preview(profile_id: str, body: VehicleSpecs, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True)
        validate_specs(body)
        if not vehicle_availability(db, settings)["estimates"]:
            raise HTTPException(409, "Vehicle estimates are unavailable. You can still track a manual value.")
        return market_preview(db, carapi_key(db, settings), body)

    @app.post(PREFIX, status_code=201)
    def create(profile_id: str, body: VehicleCreate, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        validate_specs(body)
        if not valid_date(body.date):
            raise HTTPException(422, "Choose a valid valuation date.")
        item = manual_item(db, profile_id)
        request_id = str(body.request_id)
        account = db.scalar(select(Account).where(Account.item_id == item.id, Account.provider_id == request_id))
        if account is not None:
            row = db.get(Vehicle, (profile_id, account.id))
            if row is None:
                raise HTTPException(409, "This request already created a different type of account.")
            return vehicle_json(db, row, account)
        validate_loan(db, profile_id, body.loan_id)
        account = Account(profile_id=profile_id, item_id=item.id, provider_id=request_id, kind="car",
                          name=body.name, currency=body.currency, balance=body.amount)
        db.add(account)
        db.flush()
        values = body.model_dump(include=set(VehicleDetails.model_fields))
        row = Vehicle(profile_id=profile_id, account_id=account.id, **values)
        db.add(row)
        write_value(db, account, body.date, body.amount)
        db.commit()
        return vehicle_json(db, row, account)

    @app.get(PREFIX + "/{account_id}")
    def details(profile_id: str, account_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id)
        row, account = get_vehicle(db, profile_id, account_id)
        return vehicle_json(db, row, account)

    @app.put(PREFIX + "/{account_id}/details")
    def edit(profile_id: str, account_id: str, body: VehicleDetails, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        validate_specs(body)
        validate_loan(db, profile_id, body.loan_id)
        row, account = get_vehicle(db, profile_id, account_id)
        for key, value in body.model_dump().items():
            setattr(row, key, value)
        db.commit()
        return vehicle_json(db, row, account)

    @app.put(PREFIX + "/{account_id}/value")
    def set_value(profile_id: str, account_id: str, body: ValueUpdate, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        row, account = get_vehicle(db, profile_id, account_id)
        first, latest = value_day(db, row, first=True), value_day(db, row)
        if row.sold_on:
            raise HTTPException(409, "This vehicle has been marked sold.")
        if not valid_date(body.date) or (first and body.date < first):
            raise HTTPException(422, "Choose a date on or after the first recorded valuation.")
        write_value(db, account, body.date, body.amount)
        if latest is None or body.date >= latest:
            account.balance = body.amount
        db.commit()
        return vehicle_json(db, row, account)

    @app.put(PREFIX + "/{account_id}/sale")
    def mark_sold(profile_id: str, account_id: str, body: Sale, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        row, account = get_vehicle(db, profile_id, account_id)
        if row.sold_on == body.date:
            return vehicle_json(db, row, account)
        if row.sold_on:
            raise HTTPException(409, "This vehicle is already sold.")
        latest = value_day(db, row)
        if not valid_date(body.date) or (latest and body.date < latest):
            raise HTTPException(422, "Choose a sale date on or after the latest valuation.")
        row.sold_on, account.balance, account.archived_at = body.date, 0, now()
        write_value(db, account, body.date, 0)
        db.commit()
        return vehicle_json(db, row, account)
