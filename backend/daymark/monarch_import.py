import csv
import hashlib
import hmac
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from .db import Account, BalanceSnapshot, Category, Transaction
from .ledger import classify, normalize, profile_rules, provider_categories
from .manual_accounts import opening_dates
from .ofx_import import statement_row, statement_transactions
from .review import imported_tags
from .security import require_profile


MAX_ROWS = 5000
MAX_CSV = 2 * 1024 * 1024
MAX_BODY = 6 * MAX_CSV + 100_000
AMOUNT = re.compile(r"-?\$?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?")
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class ImportRequest(BaseModel):
    kind: Literal["transactions", "balances"]
    csv: str = Field(min_length=1, max_length=MAX_CSV)
    format: Literal["csv", "ofx"] = "csv"
    accounts: dict[str, str] = Field(default_factory=dict, max_length=100)
    preview_token: str = Field(default="", max_length=64)
    include_possible: set[int] = Field(default_factory=set, max_length=MAX_ROWS)


@dataclass
class Entry:
    number: int
    source_account: str
    day: date
    amount: int
    merchant: str = ""
    statement: str = ""
    category: str = ""
    monarch_id: str = ""
    notes: str = ""
    tags: str = ""
    currency: str = ""


def money(text):
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    if len(text) > 24 or not AMOUNT.fullmatch(text):
        raise ValueError("Use a signed amount with up to two decimal places.")
    value = int(Decimal(text.replace("$", "").replace(",", "")) * 100)
    if abs(value) > 10 ** 15:
        raise ValueError("This amount is too large.")
    return value


def parse_rows(body):
    if body.format == "ofx":
        if body.kind != "transactions":
            raise HTTPException(422, "OFX import supports transactions.")
        currency, records = statement_transactions(body.csv, MAX_ROWS)
        rows, invalid = [], {}
        for number, record in enumerate(records, 1):
            try:
                day, amount, identifier, name, memo = statement_row(record)
                rows.append(Entry(number, "", day, money(amount.removeprefix("+")), name, memo,
                                  monarch_id="ofx:" + identifier, currency=currency))
            except ValueError as error:
                invalid[number] = {"row": number, "status": "invalid", "reason": str(error)}
        return rows, invalid
    try:
        reader = csv.reader(io.StringIO(body.csv.removeprefix("\ufeff"), newline=""), strict=True)
        header = [part.strip().lower() for part in next(reader, ())]
        value_columns = {"amount"} if body.kind == "transactions" else {"balance", "amount"}
        if ("date" not in header or not value_columns.intersection(header)
                or len(header) != len(set(header)) or len(header) > 100):
            raise HTTPException(422, "Expected unique CSV columns with Date and Amount or Balance.")
        rows, invalid = [], {}
        for number, fields in enumerate(reader, 2):
            if number - 1 > MAX_ROWS:
                raise HTTPException(422, "Split the CSV into files of at most 5,000 rows.")
            if not any(field.strip() for field in fields):
                continue
            try:
                if len(fields) != len(header):
                    raise ValueError("This row has the wrong number of columns.")
                values = dict(zip(header, (field.strip() for field in fields), strict=True))
                raw_day = values["date"]
                if not ISO_DATE.fullmatch(raw_day):
                    raise ValueError("Use dates in YYYY-MM-DD format.")
                try:
                    day = date.fromisoformat(raw_day)
                except ValueError:
                    raise ValueError("This date is invalid.") from None
                if body.kind == "balances" and day > date.today():
                    raise ValueError("Balance history cannot contain future dates.")
                source_account = values.get("account") or values.get("account name") or ""
                if len(source_account) > 200 or any("\x00" in field for field in fields):
                    raise ValueError("This row contains an unsupported account name or character.")
                amount = money(values.get("balance", values.get("amount", "")) if body.kind == "balances" else values["amount"])
                merchant = values.get("merchant") or values.get("description") or ""
                statement = values.get("original statement") or values.get("original description") or merchant
                rows.append(Entry(
                    number, source_account, day, amount, (merchant or statement or "Unknown merchant")[:250],
                    statement[:4000], values.get("category", "")[:200], values.get("id") or values.get("transaction id", ""),
                    values.get("notes", "")[:4000], (values.get("tags") or values.get("labels") or "")[:2000],
                    values.get("currency", "").upper(),
                ))
            except ValueError as error:
                invalid[number] = {"row": number, "status": "invalid", "reason": str(error)}
    except csv.Error:
        raise HTTPException(422, "The CSV could not be read. Check its quoting and column lengths.") from None
    if not rows and not invalid:
        raise HTTPException(422, "This CSV has no data rows.")
    if len({row.source_account for row in rows}) > 100:
        raise HTTPException(422, "Split this file into groups of at most 100 accounts.")
    return rows, invalid


def stable_key(*values):
    return "monarch:" + hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def mapped_transactions(db, profile_id, mapped, file_digest):
    if not mapped:
        return {}, {}
    dates = [row.day for row, _ in mapped]
    account_ids = {account.id for _, account in mapped}
    fields = {(account.id, row.day, row.amount, account.currency) for row, account in mapped}
    overlaps = defaultdict(list)
    for transaction in db.scalars(select(Transaction).where(
            Transaction.profile_id == profile_id, Transaction.account_id.in_(account_ids),
            Transaction.date.between(min(dates), max(dates))
    ).order_by(Transaction.id)):
        key = (transaction.account_id, transaction.date, transaction.amount, transaction.currency)
        if key in fields:
            overlaps[key].append(transaction)
    occurrences = Counter()
    keys = {}
    for row, account in mapped:
        if row.monarch_id:
            keys[row.number] = stable_key(account.id, "id", row.monarch_id)
        else:
            parts = (account.id, row.day.isoformat(), row.amount, normalize(row.merchant), normalize(row.statement))
            occurrences[parts] += 1
            keys[row.number] = stable_key(file_digest, *parts, occurrences[parts])
    return keys, overlaps


def existing_import_keys(db, profile_id, keys):
    ids = list(set(keys.values()))
    return {
        value for start in range(0, len(ids), 500)
        for value in db.scalars(select(Transaction.provider_id).where(
            Transaction.profile_id == profile_id, Transaction.provider_id.in_(ids[start:start + 500])))
    }


def preview_import(db, profile_id, body):
    rows, details = parse_rows(body)
    accounts = {account.id: account for account in db.scalars(select(Account).where(
        Account.profile_id == profile_id, Account.kind != "car"))}
    if any(account_id not in accounts for account_id in body.accounts.values()):
        raise HTTPException(422, "Choose an account from this profile.")
    source_accounts = sorted({row.source_account for row in rows}, key=str.casefold)
    opened = opening_dates(db, profile_id, set(body.accounts.values()))
    mapped = []
    for row in rows:
        account = accounts.get(body.accounts.get(row.source_account, ""))
        detail = {"row": row.number, "date": row.day.isoformat(), "amount": row.amount, "account": row.source_account,
                  "merchant": row.merchant if body.kind == "transactions" else "", "status": "unmapped",
                  "reason": "Choose a Daymark account."}
        details[row.number] = detail
        if account:
            detail["currency"] = account.currency
            if row.currency and row.currency != account.currency.upper():
                detail.update(status="invalid", reason="The CSV currency differs from the selected account.")
            elif account.id in opened and row.day >= opened[account.id]:
                detail.update(status="invalid", reason="This date is covered by the manual account's balance ledger.")
            else:
                mapped.append((row, account))

    if body.kind == "transactions":
        file_digest = hashlib.sha256(body.csv.removeprefix("\ufeff").replace("\r\n", "\n").encode()).hexdigest()
        specs = transaction_previews(db, profile_id, mapped, details, file_digest)
    else:
        specs = balance_previews(db, profile_id, mapped, details)
    summary = {status: 0 for status in ("ready", "possible", "duplicate", "conflict", "invalid", "unmapped")}
    for detail in details.values():
        summary[detail["status"]] += 1
    return {"accounts": source_accounts, "rows": [details[number] for number in sorted(details)], "counts": summary}, specs


def transaction_previews(db, profile_id, mapped, details, file_digest):
    keys, overlaps = mapped_transactions(db, profile_id, mapped, file_digest)
    imported = existing_import_keys(db, profile_id, keys)
    categories = defaultdict(list)
    for category in db.scalars(select(Category).where(
            Category.profile_id == profile_id, Category.group.is_(False), Category.archived_at.is_(None))):
        categories[normalize(category.name)].append(category)
    seen = {}
    conflicting = set()
    for row, _ in mapped:
        key = keys[row.number]
        signature = (row.day, row.amount, normalize(row.merchant), normalize(row.statement))
        if seen.setdefault(key, signature) != signature:
            conflicting.add(key)
    specs = {}
    processed = set()
    for row, account in mapped:
        key = keys[row.number]
        detail = details[row.number]
        if key in conflicting:
            detail.update(status="conflict", reason="This transaction ID has different amounts, dates, or descriptions in the file.")
            continue
        if key in imported or key in processed:
            detail.update(status="duplicate", reason="Already imported." if key in imported else "Repeated transaction ID in this file.")
            continue
        processed.add(key)
        matches = overlaps[(account.id, row.day, row.amount, account.currency)]
        if matches:
            count = len(matches)
            detail.update(status="possible", reason=f"{count} existing transaction{'s' if count != 1 else ''} with the same date and amount.",
                          matches=[{"id": match.id, "merchant": match.merchant, "pending": match.pending,
                                    "source": "monarch" if match.provider_id.startswith("monarch:") else "bank"}
                                   for match in matches[:5]])
        else:
            detail.update(status="ready", reason="Ready to import.")
        choices = categories[normalize(row.category)]
        category = choices[0] if len(choices) == 1 else None
        detail["category"] = category.name if category else None
        detail["categoryId"] = category.id if category else None
        if row.category and not category:
            detail["unmappedCategory"] = row.category
        specs[row.number] = (row, account, key, category)
    return specs


def balance_previews(db, profile_id, mapped, details):
    if not mapped:
        return {}
    dates = [row.day for row, _ in mapped]
    account_ids = {account.id for _, account in mapped}
    existing = {(row.account_id, row.date): row for row in db.scalars(select(BalanceSnapshot).where(
        BalanceSnapshot.profile_id == profile_id, BalanceSnapshot.account_id.in_(account_ids),
        BalanceSnapshot.date.between(min(dates), max(dates))))}
    amounts = defaultdict(set)
    for row, account in mapped:
        amounts[(account.id, row.day)].add(row.amount)
    seen, specs = set(), {}
    for row, account in mapped:
        key = (account.id, row.day)
        detail = details[row.number]
        previous = existing.get(key)
        if previous:
            same = previous.balance == row.amount and previous.currency == account.currency
            detail.update(status="duplicate" if same else "conflict",
                          reason="Balance already recorded." if same else "A different balance already exists for this account and date.",
                          existingBalance=previous.balance, existingCurrency=previous.currency)
        elif len(amounts[key]) > 1:
            detail.update(status="conflict", reason="The CSV has different balances for this account and date.")
        elif key in seen:
            detail.update(status="duplicate", reason="Repeated balance in this file.")
        else:
            seen.add(key)
            detail.update(status="ready", reason="Ready to import.")
            specs[row.number] = (row, account)
    return specs


def preview_token(settings, profile_id, body, result):
    data = json.dumps(["daymark-monarch-preview", profile_id, body.kind, body.format, body.csv, body.accounts, result],
                      sort_keys=True, separators=(",", ":")).encode()
    return hmac.digest(settings.session_secret.get_secret_value().encode(), data, "sha256").hex()


def write_import(db, profile_id, body, result, specs):
    possible = {entry["row"] for entry in result["rows"] if entry["status"] == "possible"}
    if body.include_possible - possible:
        raise HTTPException(422, "Only rows marked as possible duplicates can be included manually.")
    accepted = {entry["row"] for entry in result["rows"] if entry["status"] == "ready"} | body.include_possible
    rules = profile_rules(db, profile_id) if body.kind == "transactions" else []
    choices = provider_categories(db, profile_id) if body.kind == "transactions" else {}
    credit_accounts = set()
    for number in sorted(accepted):
        if body.kind == "balances":
            row, account = specs[number]
            db.add(BalanceSnapshot(profile_id=profile_id, account_id=account.id, date=row.day, balance=row.amount,
                                   currency=account.currency, source="monarch"))
        else:
            row, account, key, category = specs[number]
            entry = Transaction(
                profile_id=profile_id, account_id=account.id, item_id=account.item_id, provider_id=key, date=row.day,
                merchant=row.merchant, description=row.statement or row.merchant, amount=row.amount, currency=account.currency,
                pending=False, transfer=(category is not None and category.kind == "transfer") or
                normalize(row.category) in {"transfer", "credit card payment", "balance adjustments"},
                tags=imported_tags(row.tags),
                monarch_details={"category": row.category, "notes": row.notes, "tags": row.tags},
            )
            if category:
                entry.category_id, entry.category_source = category.id, "manual"
            else:
                classify(entry, rules, choices)
            db.add(entry)
            if entry.amount > 0 and not entry.transfer:
                credit_accounts.add(account.id)
    if credit_accounts:
        from .refunds import reconcile_refunds
        reconcile_refunds(db, profile_id, credit_accounts)
    db.commit()
    return {"imported": len(accepted), "skipped": len(result["rows"]) - len(accepted)}


async def read_import(request):
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
        raise HTTPException(415, "Expected a JSON import request.")
    payload = bytearray()
    async for block in request.stream():
        if len(payload) + len(block) > MAX_BODY:
            raise HTTPException(413, "The import request is too large.")
        payload.extend(block)
    try:
        body = ImportRequest.model_validate_json(payload)
    except ValidationError:
        raise HTTPException(422, "The import request is invalid. Choose a file under 2 MB.") from None
    if len(body.csv.encode()) > MAX_CSV:
        raise HTTPException(413, "Choose a file under 2 MB.")
    return body


def mount_monarch_routes(app, settings, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}"

    def run_import(db, user, profile_id, body, *, commit):
        require_profile(db, user, profile_id, owner=True, lock=commit)
        result, specs = preview_import(db, profile_id, body)
        token = preview_token(settings, profile_id, body, result)
        if not commit:
            return {**result, "previewToken": token}
        if not hmac.compare_digest(body.preview_token.encode(), token.encode()):
            raise HTTPException(409, "The file, mapping, or ledger has changed. Refresh the preview before importing.")
        if result["counts"]["unmapped"]:
            raise HTTPException(422, "Map every account before importing.")
        return write_import(db, profile_id, body, result, specs)

    @app.post(prefix + "/imports/monarch/preview")
    async def preview(profile_id: str, request: Request, db: Database, user: WriteUser):
        body = await read_import(request)
        return await run_in_threadpool(run_import, db, user, profile_id, body, commit=False)

    @app.post(prefix + "/imports/monarch/commit")
    async def commit(profile_id: str, request: Request, db: Database, user: WriteUser):
        body = await read_import(request)
        return await run_in_threadpool(run_import, db, user, profile_id, body, commit=True)

    @app.get(prefix + "/accounts/{account_id}/balance-history")
    def history(profile_id: str, account_id: str, db: Database, user: ReadUser,
                before: date | None = None, limit: int = Query(30, ge=1, le=100)):
        require_profile(db, user, profile_id)
        if not db.scalar(select(Account.id).where(Account.id == account_id, Account.profile_id == profile_id)):
            raise HTTPException(404, "Account not found")
        conditions = [BalanceSnapshot.profile_id == profile_id, BalanceSnapshot.account_id == account_id]
        if before:
            conditions.append(BalanceSnapshot.date < before)
        rows = list(db.scalars(select(BalanceSnapshot).where(*conditions).order_by(BalanceSnapshot.date.desc()).limit(limit + 1)))
        return {
            "rows": [{"date": row.date, "balance": row.balance, "currency": row.currency, "source": row.source} for row in rows[:limit]],
            "nextBefore": rows[limit - 1].date if len(rows) > limit else None,
        }
