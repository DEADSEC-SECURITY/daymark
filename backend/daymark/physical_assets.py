"""Inventory, lot accounting and evidence links for physical holdings."""

import csv
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from typing import Annotated, Literal
from urllib.parse import quote, unquote
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select

from .db import (MANUAL_SOURCE, Account, BankItem, InvestmentSnapshot, PhysicalAssetFile, PhysicalAssetRecord,
                 PhysicalAssetValuation, Transaction, TransactionPhoto, Warranty, now)
from .debt_documents import upload_body
from .exports import spreadsheet_text
from .manual_holdings import MAX_VALUE, holding_rows, manual_account, reprice_physical, save_positions
from .physical_asset_records import is_physical_holding, money_text, reference_value, valuation_point
from .receipt_storage import clean_receipt_objects, lock_receipt_object, reserve_receipt_object
from .security import lock_owned_profile, require_profile
from .transaction_details import receipt_image


class MovementInput(BaseModel):
    kind: Literal["purchase", "existing_purchase", "sale"]
    date: date
    quantity: Decimal = Field(gt=0, le=1_000_000_000, decimal_places=8)
    amount: Decimal | None = Field(default=None, ge=0, le=MAX_VALUE, decimal_places=2)


class AppraisalInput(BaseModel):
    date: date
    unit_value: Decimal = Field(ge=0, le=MAX_VALUE, decimal_places=2)
    note: str = Field(default="", max_length=300)
    active: bool = False


class AssetLinks(BaseModel):
    transaction_id: UUID | None = None
    warranty_id: UUID | None = None


def check_date(day):
    if day.year < 1900 or day > (now() + timedelta(hours=14)).date():
        raise HTTPException(422, "Choose today or an earlier date.")


def inventory_rows(db, profile_id):
    accounts = db.execute(select(Account, InvestmentSnapshot.holdings)
        .join(InvestmentSnapshot, and_(InvestmentSnapshot.profile_id == Account.profile_id,
                                      InvestmentSnapshot.account_id == Account.id))
        .join(BankItem, BankItem.id == Account.item_id)
        .where(Account.profile_id == profile_id, Account.kind == "investment", BankItem.environment == MANUAL_SOURCE))
    items = [{"accountId": account.id, "accountName": account.nickname or account.name, "holding": row}
             for account, holdings in accounts for row in holdings or () if is_physical_holding(row)]
    return sorted(items, key=lambda item: (Decimal(item["holding"]["quantity"]) == 0,
                                          item["holding"]["description"].casefold(), item["holding"]["id"]))


def current_holding(db, profile_id, account_id, holding_id):
    account = manual_account(db, profile_id, account_id)
    snapshot, rows = holding_rows(db, account)
    row = next((holding for holding in rows if holding["id"] == holding_id and is_physical_holding(holding)), None)
    if row is None:
        raise HTTPException(404, "Physical asset not found.")
    return account, snapshot, rows, row


def save_inventory_row(db, account, snapshot, rows, row):
    save_positions(db, account, snapshot, [row if item["id"] == row["id"] else item for item in rows])


def number_text(value):
    return format(value.normalize(), "f")


def acquisition(identity, day, quantity, basis, *, kind="purchase"):
    return {"id": identity, "kind": kind, "date": day, "quantity": quantity, "amount": basis,
            "remaining": quantity, "remainingCost": basis}


def record_movement(data, row, body, identity):
    lots = data.setdefault("lots", [])
    sales = data.setdefault("sales", [])
    day = body.date.isoformat()
    if sales and day < sales[-1]["date"]:
        raise HTTPException(422, "Choose a date on or after the last recorded sale.")
    quantity = Decimal(row["quantity"])
    if not lots and quantity:
        # Existing quantity can be carried forward without assuming a purchase date.
        lots.append(acquisition("opening", None, row["quantity"], row["costBasis"], kind="opening"))
    if body.kind in {"purchase", "existing_purchase"}:
        if body.kind == "existing_purchase":
            opening = next((lot for lot in lots if lot["kind"] == "opening"), None)
            if sales or opening is None or Decimal(opening["remaining"]) < body.quantity:
                raise HTTPException(422, "Only unallocated opening units can be assigned to an earlier purchase before a sale.")
            remaining = Decimal(opening["remaining"])
            opening["remaining"] = opening["quantity"] = number_text(remaining - body.quantity)
            if opening["remainingCost"] is not None:
                basis = Decimal(opening["remainingCost"])
                opening["remainingCost"] = opening["amount"] = money_text(
                    basis - Decimal(money_text(basis * body.quantity / remaining)))
        elif quantity + body.quantity > Decimal("1000000000"):
            raise HTTPException(422, "This purchase would exceed the supported quantity.")
        else:
            quantity += body.quantity
        amount = money_text(body.amount) if body.amount is not None else None
        lots.append(acquisition(identity, day, number_text(body.quantity), amount))
    else:
        if body.amount is None:
            raise HTTPException(422, "Enter the sale proceeds.")
        eligible = sorted((lot for lot in lots if Decimal(lot["remaining"]) and (lot["date"] or "") <= day),
                          key=lambda lot: (lot["date"] or "", lot["id"]))
        if body.quantity > sum(Decimal(lot["remaining"]) for lot in eligible):
            raise HTTPException(422, "That quantity was not available on the sale date.")
        allocated_cost = Decimal(0)
        known_cost = True
        outstanding = body.quantity
        for lot in eligible:
            remaining = Decimal(lot["remaining"])
            taken = min(remaining, outstanding)
            lot["remaining"] = number_text(remaining - taken)
            if lot["remainingCost"] is None:
                known_cost = False
            else:
                basis = Decimal(lot["remainingCost"])
                allocated = Decimal(money_text(basis * taken / remaining))
                allocated_cost += allocated
                lot["remainingCost"] = money_text(basis - allocated)
            outstanding -= taken
            if not outstanding:
                break
        sales.append({"id": identity, "kind": "sale", "date": day, "quantity": number_text(body.quantity),
                      "amount": money_text(body.amount), "basis": money_text(allocated_cost) if known_cost else None,
                      "gain": money_text(body.amount - allocated_cost) if known_cost else None})
        quantity -= body.quantity
    remaining_lots = [lot for lot in lots if Decimal(lot["remaining"])]
    remaining_basis = sum((Decimal(lot["remainingCost"] or 0) for lot in remaining_lots), Decimal(0))
    if remaining_basis > MAX_VALUE:
        raise HTTPException(422, "This activity would exceed the supported cost basis.")
    context = {**row, "quantity": number_text(quantity),
               "costBasis": money_text(remaining_basis) if all(lot["remainingCost"] is not None for lot in remaining_lots)
               else None}
    return context


def owned_transaction(db, profile_id, entry_id):
    if entry_id:
        return db.scalar(select(Transaction).where(Transaction.profile_id == profile_id, Transaction.id == str(entry_id)))
    return None


def transaction_link(transaction):
    return {"id": transaction.id, "name": transaction.merchant_override or transaction.merchant, "date": transaction.date}


def warranty_link(warranty):
    return {"id": warranty.id, "name": warranty.name, "date": warranty.purchased_on}


def linked_evidence(db, key, data):
    profile_id, account_id, holding_id = key
    purchase = owned_transaction(db, profile_id, data.get("transactionId"))
    warranty = db.get(Warranty, (profile_id, data["warrantyId"])) if data.get("warrantyId") else None
    prefix = f"/api/profiles/{profile_id}"
    files = []
    if purchase:
        photos = db.scalars(select(TransactionPhoto.id).where(
            TransactionPhoto.profile_id == profile_id, TransactionPhoto.transaction_id == purchase.id))
        files.extend({"name": f"Purchase receipt {index}", "url": f"{prefix}/transactions/{purchase.id}/photos/{photo}"}
                     for index, photo in enumerate(photos, 1))
    if warranty:
        files.extend({"name": entry.name, "url": f"{prefix}/warranties/{warranty.id}/files/{entry.id}"}
                     for entry in warranty.files)
    attachments = db.scalars(select(PhysicalAssetFile).where(
        PhysicalAssetFile.profile_id == profile_id, PhysicalAssetFile.account_id == account_id,
        PhysicalAssetFile.holding_id == holding_id,
    ).order_by(PhysicalAssetFile.name, PhysicalAssetFile.id))
    files.extend({"id": entry.id, "name": entry.name,
                  "url": f"{prefix}/physical-assets/{account_id}/{holding_id}/files/{entry.id}"} for entry in attachments)
    return {"purchase": transaction_link(purchase) if purchase else None,
            "warranty": warranty_link(warranty) if warranty else None, "files": files}


def profile_asset_csv(db, profile_id):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Asset", "Account", "Type", "Quantity", "Currency", "Net worth value", "Value date", "Cost basis",
                     "Reference value", "Appraisal per unit", "Appraisal currency", "Appraisal date",
                     "Purchase", "Warranty", "Evidence filenames"))
    records = {(record.account_id, record.holding_id): record.data for record in db.scalars(
        select(PhysicalAssetRecord).where(PhysicalAssetRecord.profile_id == profile_id))}
    for item in inventory_rows(db, profile_id):
        row = item["holding"]
        appraisal = row.get("appraisal", {})
        links = linked_evidence(db, (profile_id, item["accountId"], row["id"]),
                                records.get((item["accountId"], row["id"]), {}))
        writer.writerow((spreadsheet_text(row["description"]), spreadsheet_text(item["accountName"]),
                         spreadsheet_text(row.get("assetType") or "coin"), row["quantity"], row["currency"], row["marketValue"],
                         row["valuationDate"], row["costBasis"] or "", reference_value(row)["marketValue"],
                         appraisal.get("unitValue", ""), appraisal.get("currency", ""), appraisal.get("date", ""),
                         spreadsheet_text((links["purchase"] or {}).get("name")),
                         spreadsheet_text((links["warranty"] or {}).get("name")),
                         spreadsheet_text("; ".join(file["name"] for file in links["files"]))))
    return output.getvalue()


def save_record(db, key, data):
    record = db.get(PhysicalAssetRecord, key)
    if record is None:
        record = PhysicalAssetRecord(profile_id=key[0], account_id=key[1], holding_id=key[2])
        db.add(record)
    record.data = data


def mount_physical_assets(app, Database, ReadUser, WriteUser, factory, storage):
    prefix = "/api/profiles/{profile_id}/physical-assets"
    asset = prefix + "/{account_id}/{holding_id}"

    @app.get(prefix)
    def inventory(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return inventory_rows(db, profile_id)

    @app.get(prefix + "/links")
    def find_links(profile_id: str, db: Database, user: ReadUser, query: str = Query(min_length=2, max_length=120)):
        require_profile(db, user, profile_id, owner=True)
        terms = query.strip()
        if len(terms) < 2:
            return {"purchases": [], "warranties": []}
        transactions = db.scalars(select(Transaction).where(Transaction.profile_id == profile_id, or_(
            Transaction.merchant.icontains(terms, autoescape=True), Transaction.merchant_override.icontains(terms, autoescape=True),
        )).order_by(Transaction.date.desc(), Transaction.id).limit(12))
        warranties = db.scalars(select(Warranty).where(Warranty.profile_id == profile_id,
            Warranty.name.icontains(terms, autoescape=True)).order_by(Warranty.purchased_on.desc(), Warranty.id).limit(12))
        return {"purchases": [transaction_link(row) for row in transactions],
                "warranties": [warranty_link(row) for row in warranties]}

    @app.get(prefix + "/export.csv")
    def export(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return Response(profile_asset_csv(db, profile_id), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="daymark-physical-assets.csv"',
                                 "X-Content-Type-Options": "nosniff"})

    @app.get(asset)
    def detail(profile_id: str, account_id: UUID, holding_id: UUID, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        key = (profile_id, str(account_id), str(holding_id))
        account, _, _, row = current_holding(db, *key)
        record = db.get(PhysicalAssetRecord, key)
        data = record.data if record else {}
        points = db.scalars(select(PhysicalAssetValuation).where(
            PhysicalAssetValuation.profile_id == profile_id, PhysicalAssetValuation.account_id == key[1],
            PhysicalAssetValuation.holding_id == key[2],
        ).order_by(PhysicalAssetValuation.date.desc()).limit(730))
        history = [{"date": point.date, **point.data} for point in points]
        if not history:
            history = [{"date": row["valuationDate"], **valuation_point(row)}]
        return {"accountId": key[1], "accountName": account.nickname or account.name, "holding": row,
                "history": history[::-1], "lots": data.get("lots", []), "sales": data.get("sales", []),
                **linked_evidence(db, key, data)}

    @app.put(asset + "/movements/{movement_id}", status_code=204)
    def movement(profile_id: str, account_id: UUID, holding_id: UUID, movement_id: UUID,
                 body: MovementInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        key = (profile_id, str(account_id), str(holding_id))
        account, snapshot, rows, row = current_holding(db, *key)
        record = db.get(PhysicalAssetRecord, key)
        data = deepcopy(record.data) if record else {}
        identity = str(movement_id)
        if any(entry["id"] == identity for entry in [*data.get("lots", []), *data.get("sales", [])]):
            return
        check_date(body.date)
        changed = record_movement(data, row, body, identity)
        save_inventory_row(db, account, snapshot, rows, reprice_physical(changed, account, row.get("appraisal")))
        save_record(db, key, data)
        db.commit()

    @app.put(asset + "/appraisal", status_code=204)
    def appraisal(profile_id: str, account_id: UUID, holding_id: UUID, body: AppraisalInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        account, snapshot, rows, row = current_holding(db, profile_id, str(account_id), str(holding_id))
        check_date(body.date)
        appraisal_value = {"currency": row["currency"], "unitValue": money_text(body.unit_value),
                           "date": body.date.isoformat(), "note": body.note.strip(), "active": body.active}
        save_inventory_row(db, account, snapshot, rows, reprice_physical(row, account, appraisal_value))
        db.commit()

    @app.put(asset + "/links", status_code=204)
    def links(profile_id: str, account_id: UUID, holding_id: UUID, body: AssetLinks, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        key = (profile_id, str(account_id), str(holding_id))
        current_holding(db, *key)
        record = db.get(PhysicalAssetRecord, key)
        if body.transaction_id and owned_transaction(db, profile_id, body.transaction_id) is None:
            raise HTTPException(404, "Purchase transaction not found.")
        if body.warranty_id and db.get(Warranty, (profile_id, str(body.warranty_id))) is None:
            raise HTTPException(404, "Warranty not found.")
        data = {**(record.data if record else {}),
                "transactionId": str(body.transaction_id) if body.transaction_id else None,
                "warrantyId": str(body.warranty_id) if body.warranty_id else None}
        save_record(db, key, data)
        db.commit()

    @app.put(asset + "/files/{file_id}", status_code=204)
    def attach(profile_id: str, account_id: UUID, holding_id: UUID, file_id: UUID, db: Database, user: WriteUser,
               request: Request, data: Annotated[bytes, Depends(upload_body)]):
        require_profile(db, user, profile_id, owner=True)
        key = (profile_id, str(account_id), str(holding_id))
        current_holding(db, *key)
        if db.get(PhysicalAssetFile, (*key, str(file_id))) is not None:
            return
        if storage is None:
            raise HTTPException(503, "Document storage is not configured.")
        filename = unquote(request.headers.get("X-Daymark-Filename", "")).replace("\\", "/").split("/")[-1].strip()
        if not filename or len(filename) > 150 or any(ord(char) < 32 or ord(char) == 127 for char in filename):
            raise HTTPException(422, "Choose a filename of up to 150 characters.")
        if data.startswith(b"%PDF-"):
            content_type, extension = "application/pdf", "pdf"
        else:
            data = receipt_image(data)
            content_type, extension = "image/jpeg", "jpg"
        object_key = reserve_receipt_object(factory, extension)
        lock_owned_profile(db, user, profile_id)
        current_holding(db, *key)
        if db.get(PhysicalAssetFile, (*key, str(file_id))) is not None:
            return
        if db.get(PhysicalAssetRecord, key) is None:
            save_record(db, key, {})
            db.flush()
        lock_receipt_object(db, object_key)
        storage.put_bytes(object_key, data, content_type)
        db.add(PhysicalAssetFile(profile_id=key[0], account_id=key[1], holding_id=key[2], id=str(file_id),
                                 name=filename, content_type=content_type, object_key=object_key))
        db.commit()

    @app.get(asset + "/files/{file_id}")
    def download_file(profile_id: str, account_id: UUID, holding_id: UUID, file_id: UUID, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        entry = db.get(PhysicalAssetFile, (profile_id, str(account_id), str(holding_id), str(file_id)))
        if entry is None:
            raise HTTPException(404, "Document not found.")
        if storage is None:
            raise HTTPException(503, "Document storage is not configured.")
        return Response(storage.read(entry.object_key), media_type=entry.content_type, headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(entry.name, safe=""),
            "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin",
        })

    @app.delete(asset + "/files/{file_id}", status_code=204)
    def delete_file(profile_id: str, account_id: UUID, holding_id: UUID, file_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        entry = db.get(PhysicalAssetFile, (profile_id, str(account_id), str(holding_id), str(file_id)))
        if entry is None:
            return
        key = entry.object_key
        db.delete(entry)
        db.commit()
        if storage is not None:
            clean_receipt_objects(factory, storage, key=key)
