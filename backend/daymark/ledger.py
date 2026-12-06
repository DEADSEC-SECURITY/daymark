import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import select

from .db import Account, BankItem, Category, Profile, Rule, Transaction, now
from .plaid import PlaidError


STARTER_GROUPS = {
    "Income": ("income", ["Paychecks", "Interest", "Dividends & Capital Gains", "Other Income"]),
    "Food & Dining": ("expense", ["Groceries", "Restaurants & Bars", "Coffee Shops"]),
    "Bills & Utilities": ("expense", ["Gas & Electric", "Internet & Cable", "Phone"]),
    "Auto & Transport": ("expense", ["Public Transit", "Gas", "Auto Maintenance"]),
    "Housing": ("expense", ["Rent", "Mortgage", "Home Improvement"]),
    "Shopping": ("expense", ["General Shopping", "Clothing", "Electronics"]),
    "Other": ("expense", ["Miscellaneous"]),
    "Transfers": ("transfer", ["Transfer", "Credit Card Payment", "Balance Adjustments"]),
}
STARTER_RULES = {
    "market": "Groceries", "grocer": "Groceries", "coffee": "Coffee Shops",
    "payroll": "Paychecks", "card payment": "Credit Card Payment",
}


def normalize(value):
    chars = unicodedata.normalize("NFKD", value).lower()
    text = "".join(char for char in chars if not unicodedata.category(char).startswith("M"))
    return " ".join(re.findall(r"[^\W_]+", text, re.UNICODE))


def seed_categories(db, profile_id):
    categories = {}
    for position, (name, (kind, children)) in enumerate(STARTER_GROUPS.items()):
        group = Category(profile_id=profile_id, name=name, group=True, kind=kind, position=position)
        db.add(group)
        db.flush()
        for index, name in enumerate(children):
            child = Category(profile_id=profile_id, parent_id=group.id, name=name, kind=kind, position=index)
            db.add(child)
            categories[name] = child
    db.flush()
    for phrase, name in STARTER_RULES.items():
        db.add(Rule(profile_id=profile_id, category_id=categories[name].id,
                    phrase=phrase, normalized=phrase, match="phrase"))


def profile_rules(db, profile_id):
    return list(db.scalars(select(Rule).where(Rule.profile_id == profile_id, Rule.enabled.is_(True))))


def classify(transaction, rules):
    if transaction.category_source == "manual":
        return
    merchant = normalize(transaction.merchant)
    description = normalize(transaction.description)
    selected = next((rule for rule in sorted(rules, key=lambda rule: (
        rule.match != "merchant", -rule.priority, -len(rule.normalized), rule.id,
    )) if rule.normalized and (
        rule.normalized == merchant if rule.match == "merchant" else
        any(f" {rule.normalized} " in f" {field} " for field in (merchant, description))
    )), None)
    transaction.category_id = selected.category_id if selected else None
    transaction.category_source = "rule" if selected else "unassigned"
    transaction.category_reason = selected.phrase if selected else None


def find_category(db, profile_id, category_id, *, assignable=False):
    category = db.scalar(select(Category).where(
        Category.profile_id == profile_id, Category.id == category_id, Category.archived_at.is_(None),
    ))
    if not category or (assignable and category.group):
        raise HTTPException(404, "Category not found")
    return category


def remember(db, row, category_id):
    normalized = normalize(row.merchant)
    if not normalized or len(normalized) > 200 or row.transfer:
        return False
    rule = db.scalar(select(Rule).where(
        Rule.profile_id == row.profile_id, Rule.match == "merchant", Rule.normalized == normalized,
    ))
    if not rule:
        rule = Rule(profile_id=row.profile_id, normalized=normalized, match="merchant", phrase=row.merchant[:200])
        db.add(rule)
    rule.category_id = category_id
    rule.from_correction = True
    rule.enabled = True
    return True


def money_minor(amount):
    return None if amount is None else int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def time_value(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise PlaidError("PLAID_BAD_TIMESTAMP")
    return parsed


def save_accounts(db, item, entries):
    accounts = {entry.provider_id: entry for entry in db.scalars(
        select(Account).where(Account.item_id == item.id))}
    for data in entries:
        provider_id = data["account_id"]
        account = accounts.get(provider_id)
        if not account:
            account = Account(profile_id=item.profile_id, item_id=item.id, provider_id=provider_id)
            db.add(account)
            accounts[provider_id] = account
        balances = data.get("balances") or {}
        account.name = data["name"][:200]
        account.mask = data.get("mask")
        account.kind = data["type"] if data["type"] in {"credit", "loan", "investment"} else (
            "savings" if data.get("subtype") == "savings" else "checking" if data["type"] == "depository" else "other"
        )
        account.balance = money_minor(balances.get("current"))
        account.currency = balances.get("iso_currency_code") or balances.get("unofficial_currency_code") or "unknown"
    db.flush()
    return accounts


def persist_transactions(db, item, accounts, pages):
    rows = {row.provider_id: row for row in db.scalars(select(Transaction).where(Transaction.item_id == item.id))}
    rules = profile_rules(db, item.profile_id)
    removed = set()
    for page in pages:
        for entry in [*page.get("added", []), *page.get("modified", [])]:
            account = accounts.get(entry["account_id"])
            if not account:
                raise PlaidError("PLAID_ACCOUNT_MISSING")
            key = entry["transaction_id"]
            row = rows.get(key)
            if not row:
                row = Transaction(profile_id=item.profile_id, item_id=item.id, provider_id=key)
                db.add(row)
                rows[key] = row
            row.account_id = account.id
            row.date = date.fromisoformat(entry["date"])
            row.merchant = (entry.get("merchant_name") or entry.get("name") or "Unknown merchant")[:250]
            row.description = entry.get("original_description") or entry.get("name") or row.merchant
            row.amount = -money_minor(entry["amount"])
            row.currency = entry.get("iso_currency_code") or entry.get("unofficial_currency_code") or account.currency
            row.pending = bool(entry.get("pending"))
            primary = (entry.get("personal_finance_category") or {}).get("primary") or ""
            row.transfer = primary in {"TRANSFER_IN", "TRANSFER_OUT"} or (
                (entry.get("personal_finance_category") or {}).get("detailed") == "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"
            )
            pending = rows.get(entry.get("pending_transaction_id"))
            if pending and pending.category_source == "manual" and row.category_source != "manual":
                row.category_id = pending.category_id
                row.category_source = "manual"
                row.category_reason = None
            classify(row, rules)
        removed.update(entry["transaction_id"] for entry in page.get("removed", []))
    db.flush()
    for key in removed:
        if key in rows:
            db.delete(rows[key])


def sync_item(factory, plaid, item_id):
    with factory.begin() as db:
        profile_id = db.scalar(select(BankItem.profile_id).where(BankItem.id == item_id))
        if not profile_id:
            return False
        db.scalar(select(Profile).where(Profile.id == profile_id).with_for_update())
        item = db.scalar(select(BankItem).where(BankItem.id == item_id).with_for_update())
        if not item or item.environment != plaid.settings.plaid_environment:
            return False
        next_sync = item.next_sync_at if item.next_sync_at.tzinfo else item.next_sync_at.replace(tzinfo=timezone.utc)
        if item.status != "queued" and next_sync > now():
            return False
        token = plaid.open(item.token_ciphertext)
        try:
            accounts_data = plaid.call("/accounts/get", access_token=token)
            pages, cursor = plaid.changes(token, item.cursor)
            source = plaid.call("/item/get", access_token=token)
            status = (source.get("status") or {}).get("transactions") or {}
            with db.begin_nested():
                accounts = save_accounts(db, item, accounts_data["accounts"])
                persist_transactions(db, item, accounts, pages)
                item.cursor = cursor
                item.last_import_at = now()
                item.source_updated_at = time_value(status.get("last_successful_update"))
                item.status = "ready" if cursor else "retry"
                item.error_code = None
                item.next_sync_at = now() + (timedelta(hours=6) if cursor else timedelta(minutes=2))
        except PlaidError as error:
            item.error_code = error.code
            item.status = "reconnect" if error.code == "ITEM_LOGIN_REQUIRED" else "retry"
            item.next_sync_at = now() + timedelta(minutes=30)
            return False
    return True


def category_json(category):
    return {"id": category.id, "name": category.name, "parentId": category.parent_id, "kind": category.kind,
            "group": category.group, "tone": category.tone}


def rule_json(rule):
    return {"id": rule.id, "categoryId": rule.category_id, "phrase": rule.phrase,
            "match": rule.match, "priority": rule.priority, "enabled": rule.enabled,
            "fromCorrection": rule.from_correction}


def account_json(account, item):
    return {"id": account.id, "name": account.name, "institution": item.institution,
            "mask": account.mask or "", "kind": account.kind,
            "balance": account.balance, "currency": account.currency}


def transaction_json(row, *, include_import_details=False):
    data = {"id": row.id, "accountId": row.account_id, "merchant": row.merchant, "description": row.description,
            "amount": row.amount, "currency": row.currency, "date": row.date.isoformat(),
            "categoryId": row.category_id, "categorySource": row.category_source, "categoryReason": row.category_reason,
            "pending": row.pending, "transfer": row.transfer}
    if include_import_details and row.monarch_details is not None:
        data["monarchDetails"] = row.monarch_details
    return data
