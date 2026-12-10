from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from statistics import median
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .db import Account, RecurringSeries, Transaction, now
from .ledger import normalize
from .security import require_profile


Cadence = Literal["weekly", "biweekly", "monthly", "quarterly", "annual"]
CURRENCY_PATTERN = r"^[A-Za-z0-9]{1,12}$"
PERIODS = {
    "weekly": (7, 2, 3), "biweekly": (14, 2, 3), "monthly": (30, 6, 3),
    "quarterly": (91, 10, 3), "annual": (365, 14, 2),
}
DAY_STEPS = {"weekly": 7, "biweekly": 14}
MONTH_STEPS = {"monthly": 1, "quarterly": 3, "annual": 12}
ANNUAL_COUNTS = {"weekly": 52, "biweekly": 26, "monthly": 12, "quarterly": 4, "annual": 1}


class ScheduleInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    currency: str = Field(pattern=CURRENCY_PATTERN)
    amount: int = Field(ge=-100_000_000_00, le=100_000_000_00)
    cadence: Cadence
    anchor: date
    status: Literal["active", "paused"] = "active"


class DetectionInput(BaseModel):
    detection_key: str = Field(pattern=r"^[a-f0-9]{64}$")
    accept: bool


def advance(anchor, cadence, steps):
    if cadence in DAY_STEPS:
        return anchor + timedelta(days=DAY_STEPS[cadence] * steps)
    year, month = divmod(anchor.year * 12 + anchor.month - 1 + MONTH_STEPS[cadence] * steps, 12)
    return date(year, month + 1, min(anchor.day, monthrange(year, month + 1)[1]))


def occurrences(anchor, cadence, start, end):
    if start > end:
        return []
    if cadence in DAY_STEPS:
        step = max(0, (start - anchor).days // DAY_STEPS[cadence])
    else:
        delta = (start.year - anchor.year) * 12 + start.month - anchor.month
        step = max(0, delta // MONTH_STEPS[cadence])
    result = []
    while (day := advance(anchor, cadence, step)) <= end:
        if day >= start:
            result.append(day)
        step += 1
    return result


def detect(db, profile_id, today):
    series = defaultdict(dict)
    for row in db.execute(select(Transaction.account_id, Transaction.currency, Transaction.merchant,
                                 Transaction.date, Transaction.amount).where(
        Transaction.profile_id == profile_id, Transaction.pending.is_(False), Transaction.transfer.is_(False),
        Transaction.date.between(today - timedelta(days=780), today), Transaction.amount != 0,
    ).order_by(Transaction.date)):
        merchant = normalize(row.merchant)
        if not merchant or merchant == "unknown merchant":
            continue
        key = (row.account_id, row.currency, merchant, "+" if row.amount > 0 else "-")
        if row.date in series[key]:
            series[key][row.date] = None  # Repeated same-day charges are ambiguous.
        else:
            series[key][row.date] = row
    suggestions = {}
    for key, payments in series.items():
        if not payments or payments[max(payments)] is None:
            continue
        sample = [record for record in payments.values() if record is not None][-6:]
        gaps = [(b.date - a.date).days for a, b in zip(sample, sample[1:])]
        for cadence, (days, tolerance, minimum) in PERIODS.items():
            recent = sample[-minimum:]
            if len(recent) < minimum or not all(abs(gap - days) <= tolerance for gap in gaps[-(minimum - 1):]):
                continue
            last = recent[-1]
            predicted = advance(last.date, cadence, 1)
            typical = int(median(row.amount for row in recent))
            if predicted < today - timedelta(days=tolerance) or any(
                abs(row.amount - typical) > max(150, abs(typical) * .12) for row in recent
            ):
                continue
            fingerprint = sha256("\x00".join(key).encode()).hexdigest()
            suggestions[fingerprint] = {
                "detection_key": fingerprint, "name": last.merchant[:120], "currency": last.currency,
                "amount": typical, "cadence": cadence, "anchor": predicted,
            }
            break
    return suggestions


def schedule_json(row):
    return {"id": row.id, "name": row.name, "currency": row.currency, "amount": row.amount, "cadence": row.cadence,
            "anchor": row.anchor, "status": row.status, "detected": bool(row.detection_key),
            "annual_amount": row.amount * ANNUAL_COUNTS[row.cadence]}


def upcoming(rows, start, end):
    return sorted([
        {**schedule_json(row), "date": day}
        for row in rows if row.status == "active"
        for day in occurrences(row.anchor, row.cadence, start, end)
    ], key=lambda event: (event["date"], event["name"], event["id"]))


def list_series(db, profile_id):
    return list(db.scalars(select(RecurringSeries).where(RecurringSeries.profile_id == profile_id)
                           .order_by(RecurringSeries.name, RecurringSeries.id)))


def match_payments(db, profile_id, rows, start, end, today):
    detection_keys = {row.id: row.detection_key for row in rows}
    events = upcoming(rows, start, end)
    if not events:
        return events
    window = max(tolerance for _, tolerance, _ in PERIODS.values())
    payments_by_currency = defaultdict(list)
    for payment in db.execute(select(
        Transaction.id, Transaction.account_id, Transaction.currency, Transaction.merchant,
        Transaction.merchant_override, Transaction.date, Transaction.amount,
    ).where(
        Transaction.profile_id == profile_id, Transaction.pending.is_(False), Transaction.transfer.is_(False),
        Transaction.amount != 0, Transaction.date.between(start - timedelta(days=window),
                                                         min(end + timedelta(days=window), today)),
    )):
        payments_by_currency[payment.currency].append(payment)

    candidates = []
    for event in events:
        _, tolerance, _ = PERIODS[event["cadence"]]
        due = event["date"]
        event["payment_status"] = ("missed" if (today - due).days > tolerance else
                                   "awaiting" if due <= today else "upcoming")
        event["payment"] = None
        if (due - today).days > tolerance:
            candidates.append([])
            continue
        sign = "+" if event["amount"] > 0 else "-"
        name = normalize(event["name"])
        fingerprint = detection_keys[event["id"]]
        options = []
        for payment in payments_by_currency[event["currency"]]:
            if (payment.amount > 0) != (sign == "+") or abs((payment.date - due).days) > tolerance:
                continue
            merchant = normalize(payment.merchant)
            if fingerprint:
                key = (payment.account_id, payment.currency, merchant, sign)
                if sha256("\x00".join(key).encode()).hexdigest() != fingerprint:
                    continue
            elif name not in {merchant, normalize(payment.merchant_override or "")}:
                continue
            # Allow price changes while avoiding matches to unrelated purchases at the same merchant.
            if abs(payment.amount - event["amount"]) <= max(150, abs(event["amount"]) // 2):
                options.append(payment)
        candidates.append(options)

    uses = defaultdict(int)
    for options in candidates:
        for payment in options:
            uses[payment.id] += 1
    for event, options in zip(events, candidates):
        if len(options) == 1 and uses[options[0].id] == 1:
            payment = options[0]
            event["payment_status"] = "paid"
            event["payment"] = {"id": payment.id, "date": payment.date, "amount": payment.amount,
                                "price_changed": payment.amount != event["amount"]}
        elif options:
            event["payment_status"] = "ambiguous"
    return events


def forecast(db, profile_id, rows, today):
    end = today + timedelta(days=30)
    balances = db.execute(select(Account.currency, func.sum(Account.balance)).where(
        Account.profile_id == profile_id, Account.archived_at.is_(None), Account.balance.is_not(None),
        Account.kind.in_(("checking", "savings")),
    ).group_by(Account.currency))
    events = match_payments(db, profile_id, rows, today, end, today)
    changes = defaultdict(int)
    for event in events:
        if event["payment_status"] in {"upcoming", "awaiting"}:
            changes[event["currency"], event["date"]] += event["amount"]
    result = []
    for currency, starting in balances:
        balance = low = starting
        low_on = today
        for step in range(31):
            day = today + timedelta(days=step)
            balance += changes[currency, day]
            if balance < low:
                low, low_on = balance, day
        result.append({"currency": currency, "starting": starting, "ending": balance,
                       "lowest": low, "lowest_on": low_on, "ends_on": end})
    return sorted(result, key=lambda row: row["currency"])


def mount_recurring_routes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}/recurring"

    @app.get(prefix)
    def recurring(profile_id: str, db: Database, user: ReadUser, start: date | None = None, end: date | None = None):
        profile = require_profile(db, user, profile_id)
        today = now().date()
        start, end = start or today, end or today + timedelta(days=30)
        if end < start or (end - start).days > 366 or not 1900 <= start.year <= end.year <= 2200:
            raise HTTPException(422, "Choose a period of up to one year")
        rows = list_series(db, profile_id)
        known = {row.detection_key for row in rows}
        suggestions = (item for key, item in detect(db, profile_id, today).items()
                       if key not in known) if profile.owner_id == user.id else ()
        return {"series": [schedule_json(row) for row in rows if row.status != "dismissed"],
                "events": match_payments(db, profile_id, rows, start, end, today),
                "forecast": forecast(db, profile_id, rows, today),
                "suggestions": sorted(suggestions, key=lambda item: (item["anchor"], item["name"]))}

    @app.post(prefix + "/detect", status_code=204)
    def decide_detection(profile_id: str, body: DetectionInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = db.scalar(select(RecurringSeries).where(
            RecurringSeries.profile_id == profile_id, RecurringSeries.detection_key == body.detection_key,
        ))
        if not row:
            match = detect(db, profile_id, now().date()).get(body.detection_key)
            if not match:
                raise HTTPException(409, "This suggestion has changed. Refresh recurring charges.")
            db.add(RecurringSeries(profile_id=profile_id, **match, status="active" if body.accept else "dismissed"))
        db.commit()

    def save(db, profile_id, body, series_id=None):
        if body.amount == 0 or not body.name.strip() or not 1900 <= body.anchor.year <= 2200:
            raise HTTPException(422, "Enter a name, a nonzero amount, and a valid next date")
        row = db.get(RecurringSeries, series_id) if series_id else RecurringSeries(profile_id=profile_id)
        if not row or row.profile_id != profile_id or row.status == "dismissed":
            raise HTTPException(404, "Recurring series not found")
        for key, value in body.model_dump().items():
            setattr(row, key, value.strip() if key == "name" else value)
        db.add(row)
        db.commit()
        return schedule_json(row)

    @app.post(prefix, status_code=201)
    def create(profile_id: str, body: ScheduleInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        return save(db, profile_id, body)

    @app.put(prefix + "/{series_id}")
    def update(profile_id: str, series_id: str, body: ScheduleInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        return save(db, profile_id, body, series_id)

    @app.delete(prefix + "/{series_id}", status_code=204)
    def remove(profile_id: str, series_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = db.get(RecurringSeries, series_id)
        if row and row.profile_id == profile_id:
            if row.detection_key:
                row.status = "dismissed"
            else:
                db.delete(row)
            db.commit()
