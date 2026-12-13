from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import func, select

from .category_cues import BANK_TRANSACTION_CATEGORIES, MERCHANT_CATEGORIES, bank_code_category, cue_category, normalize
from .db import AICategoryAssessment, MANUAL_ENTRY_PREFIX, MANUAL_SOURCE, Account, BalanceSnapshot, BankItem, Category, Profile, Rule, Transaction, TransactionPhoto, TransactionSplit, Warranty, now
from .plaid import PlaidError


STARTER_GROUPS = {
    "Income": ("income", ["Paychecks", "Interest", "Dividends & Capital Gains", "Other Income"]),
    "Food & Dining": ("expense", ["Groceries", "Restaurants & Bars", "Coffee Shops"]),
    "Bills & Utilities": ("expense", ["Gas & Electric", "Internet & Cable", "Phone"]),
    "Auto & Transport": ("expense", ["Public Transit", "Gas", "Auto Maintenance"]),
    "Housing": ("expense", ["Rent", "Mortgage", "Home Improvement"]),
    "Shopping": ("expense", ["General Shopping", "Clothing", "Electronics"]),
    "Health & Wellness": ("expense", ["Medical Visits", "Pharmacy", "Other Medical"]),
    "Travel": ("expense", ["Flights", "Hotels", "Car Rentals", "Other Travel"]),
    "Other": ("expense", ["Miscellaneous"]),
    "Transfers": ("transfer", ["Transfer", "Credit Card Payment", "Balance Adjustments"]),
}
STARTER_RULES = {
    "market": "Groceries", "grocer": "Groceries", "coffee": "Coffee Shops",
    "payroll": "Paychecks", "card payment": "Credit Card Payment",
}
PLAID_DETAIL_CATEGORIES = {
    "INCOME_SALARY": "Paychecks",
    "INCOME_INTEREST_EARNED": "Interest",
    "INCOME_DIVIDENDS": "Dividends & Capital Gains",
    "FOOD_AND_DRINK_GROCERIES": "Groceries",
    "FOOD_AND_DRINK_COFFEE": "Coffee Shops",
    "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY": "Gas & Electric",
    "RENT_AND_UTILITIES_INTERNET_AND_CABLE": "Internet & Cable",
    "RENT_AND_UTILITIES_TELEPHONE": "Phone",
    "RENT_AND_UTILITIES_RENT": "Rent",
    "LOAN_PAYMENTS_MORTGAGE_PAYMENT": "Mortgage",
    "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT": "Credit Card Payment",
    "TRANSPORTATION_PUBLIC_TRANSIT": "Public Transit",
    "TRANSPORTATION_GAS": "Gas",
    "GENERAL_SERVICES_AUTOMOTIVE": "Auto Maintenance",
    "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES": "Clothing",
    "GENERAL_MERCHANDISE_ELECTRONICS": "Electronics",
    "MEDICAL_PRIMARY_CARE": "Medical Visits",
    "MEDICAL_DENTAL_CARE": "Medical Visits",
    "MEDICAL_EYE_CARE": "Medical Visits",
    "MEDICAL_PHARMACIES_AND_SUPPLEMENTS": "Pharmacy",
    "MEDICAL_VETERINARY_SERVICES": "Miscellaneous",
    "TRAVEL_FLIGHTS": "Flights",
    "TRAVEL_LODGING": "Hotels",
    "TRAVEL_RENTAL_CARS": "Car Rentals",
}
PLAID_PRIMARY_CATEGORIES = {
    "INCOME": "Other Income",
    "TRANSFER_IN": "Transfer",
    "TRANSFER_OUT": "Transfer",
    "LOAN_DISBURSEMENTS": "Transfer",
    "FOOD_AND_DRINK": "Restaurants & Bars",
    "GENERAL_MERCHANDISE": "General Shopping",
    "HOME_IMPROVEMENT": "Home Improvement",
    "MEDICAL": "Other Medical",
    "TRAVEL": "Other Travel",
    **dict.fromkeys((
        "BANK_FEES", "ENTERTAINMENT", "GENERAL_SERVICES", "GOVERNMENT_AND_NON_PROFIT", "LOAN_PAYMENTS",
        "OTHER", "PERSONAL_CARE", "RENT_AND_UTILITIES", "TRANSPORTATION",
    ), "Miscellaneous"),
}


def seed_categories(db, profile_id):
    categories = {}
    for position, (name, (kind, children)) in enumerate(STARTER_GROUPS.items()):
        group = Category(profile_id=profile_id, name=name, group=True, kind=kind, position=position)
        db.add(group)
        db.flush()
        for index, name in enumerate(children):
            child = Category(profile_id=profile_id, parent_id=group.id, name=name, automatic_key=name, kind=kind, position=index)
            db.add(child)
            categories[name] = child
    db.flush()
    for phrase, name in STARTER_RULES.items():
        db.add(Rule(profile_id=profile_id, category_id=categories[name].id,
                    phrase=phrase, normalized=phrase, match="phrase"))


def profile_rules(db, profile_id):
    return list(db.scalars(select(Rule).where(Rule.profile_id == profile_id, Rule.enabled.is_(True))))


def provider_categories(db, profile_id):
    categories = db.execute(select(Category.automatic_key, Category.id, Category.name, Category.kind).where(
        Category.profile_id == profile_id, Category.group.is_(False), Category.archived_at.is_(None),
    ))
    matches = {}
    optional = {}
    aliases = {"taxes": "Taxes", "bank fees": "Bank Fees", "financial fees": "Bank Fees"}
    for key, category_id, name, kind in categories:
        # Existing profiles can have duplicate leaf names in different groups.
        if key:
            matches[key] = category_id if key not in matches else None
        if kind == "expense" and (alias := aliases.get(normalize(name))):
            optional[alias] = category_id if alias not in optional else None
    return optional | matches


def needs_review(row):
    uncategorized = (row.refund_category_id == "" if row.refund_category_id is not None
                     else row.category_id is None and not row.splits)
    return row.review_status == "needs_review" or (row.review_status is None and not row.pending and uncategorized)


def rule_matches(rule, transaction):
    filters = rule.filters or {}
    if filters.get("account_id") and filters["account_id"] != transaction.account_id:
        return False
    amount = abs(transaction.amount)
    if filters.get("minimum") is not None and amount < filters["minimum"]:
        return False
    if filters.get("maximum") is not None and amount > filters["maximum"]:
        return False
    if rule.match == "any":
        return True
    phrase = normalize(rule.phrase)
    merchant = normalize(transaction.merchant)
    if rule.match == "merchant":
        return phrase == merchant
    return any(f" {phrase} " in f" {field} " for field in (merchant, normalize(transaction.description)))


def classify(transaction, rules, provider_choices=None):
    if transaction.category_source == "manual":
        return
    selected = next((rule for rule in sorted(rules, key=lambda rule: (
        rule.match == "any", rule.match != "merchant", -rule.priority, -len(rule.phrase), rule.id,
    )) if rule_matches(rule, transaction)), None)
    if selected:
        transaction.category_id, transaction.category_source, transaction.category_reason = selected.category_id, "rule", selected.phrase or "Account or amount"
        if (selected.filters or {}).get("flag_review") and transaction.review_status is None:
            transaction.review_status = "needs_review"
        return
    name = PLAID_DETAIL_CATEGORIES.get(transaction.plaid_detail) or PLAID_PRIMARY_CATEGORIES.get(transaction.plaid_primary)
    transaction.category_id = provider_choices.get(name) if provider_choices else None
    transaction.category_source = "provider" if transaction.category_id else "unassigned"
    transaction.category_reason = None
    if not transaction.category_id and provider_choices and not transaction.splits:
        merchant_category = (MERCHANT_CATEGORIES.get(transaction.merchant_category_code)
                             if transaction.amount < 0 and not transaction.transfer else None)
        if not transaction.transfer and (matched := bank_code_category(
            transaction.bank_transaction_code, transaction.amount, provider_choices,
        )):
            transaction.category_id, transaction.category_source, transaction.category_reason = matched, "provider", "Bank transaction code"
        elif matched := provider_choices.get(merchant_category):
            transaction.category_id, transaction.category_source, transaction.category_reason = matched, "provider", "Merchant category code"
        elif hint := cue_category(transaction.merchant, transaction.description, transaction.amount, provider_choices,
                                  known_transfer=transaction.transfer):
            transaction.category_id, transaction.category_source, transaction.category_reason = hint, "provider", "Statement cues"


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


def nonnegative_minor(value, limit):
    try:
        minor = money_minor(value)
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        return None
    return minor if minor is not None and 0 <= minor <= limit else None


def save_liabilities(accounts, liability_data):
    if not isinstance(liability_data, dict):
        return
    for kind in ("credit", "student", "mortgage"):
        records = liability_data.get(kind)
        for record in records if isinstance(records, list) else ():
            if not isinstance(record, dict) or not isinstance(record.get("account_id"), str):
                continue
            account = accounts.get(record.get("account_id"))
            if account is None or account.kind not in {"credit", "loan"}:
                continue
            minimum = record.get("minimum_payment_amount")
            apr = record.get("interest_rate_percentage")
            if kind == "credit":
                rates = [entry.get("apr_percentage") for entry in (record.get("aprs") or ())
                         if isinstance(entry, dict) and entry.get("apr_type") == "purchase_apr"]
                apr = rates[0] if len(rates) == 1 else None
            if kind == "mortgage":
                interest = record.get("interest_rate")
                apr = interest.get("percentage") if isinstance(interest, dict) else None
                minimum = record.get("next_monthly_payment")
            account.provider_apr_bps = nonnegative_minor(apr, 100_000)
            account.provider_minimum = nonnegative_minor(minimum, 9_999_999_999)


def time_value(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise PlaidError("PLAID_BAD_TIMESTAMP")
    return parsed


def save_accounts(db, item, entries, *, snapshot_source="plaid"):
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
        previous_kind = account.kind
        account.kind = data["type"] if data["type"] in {"credit", "loan", "investment"} else (
            "savings" if data.get("subtype") == "savings" else "checking" if data["type"] == "depository" else "other"
        )
        subtype = data.get("subtype")
        if subtype or previous_kind != account.kind:
            account.provider_subtype = subtype[:48] if subtype else None
        account.balance = money_minor(balances.get("current"))
        account.currency = balances.get("iso_currency_code") or balances.get("unofficial_currency_code") or "unknown"
        if data.get("country"):
            account.country = data["country"]
    db.flush()
    today = now().date()
    for data in entries:
        account = accounts[data["account_id"]]
        if account.balance is None:
            continue
        snapshot = db.get(BalanceSnapshot, (item.profile_id, account.id, today))
        if snapshot is None:
            db.add(BalanceSnapshot(profile_id=item.profile_id, account_id=account.id, date=today,
                                   balance=account.balance, currency=account.currency, source=snapshot_source))
        elif snapshot.source == snapshot_source:
            snapshot.balance, snapshot.currency = account.balance, account.currency
    return accounts


def apply_feed_categories(row, entry):
    code = str(entry.get("merchant_category_code") or "")
    if len(code) == 4 and code.isascii() and code.isdecimal():
        row.merchant_category_code = code
    bank_code = entry.get("bank_transaction_code")
    if isinstance(bank_code, str) and bank_code in BANK_TRANSACTION_CATEGORIES:
        row.bank_transaction_code = bank_code
    category = entry.get("personal_finance_category") or {}
    row.plaid_primary = (category.get("primary") or "")[:80] or None
    row.plaid_detail = (category.get("detailed") or "")[:120] or None
    row.transfer = row.plaid_primary in {"TRANSFER_IN", "TRANSFER_OUT", "LOAN_DISBURSEMENTS"} or (
        row.plaid_detail == "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"
    )


def enrich_transactions(rows, entries, rules, provider_choices):
    for entry in entries:
        row = rows.get(entry["transaction_id"])
        if row:
            apply_feed_categories(row, entry)
            classify(row, rules, provider_choices)


def persist_transactions(db, item, accounts, pages, history=()):
    rows = {row.provider_id: row for row in db.scalars(select(Transaction).where(Transaction.item_id == item.id))}
    pending_costs = {row: -row.amount for row in rows.values() if row.pending and row.amount < 0}
    replacements = {}
    rules = profile_rules(db, item.profile_id)
    provider_choices = provider_categories(db, item.profile_id)
    enrich_transactions(rows, history, rules, provider_choices)
    removed = set()
    updated = set()
    changed_accounts = {accounts[entry["account_id"]].id for entry in history if entry.get("account_id") in accounts}
    for page in pages:
        for entry in [*page.get("added", []), *page.get("modified", [])]:
            account = accounts.get(entry["account_id"])
            if not account:
                raise PlaidError("PLAID_ACCOUNT_MISSING")
            changed_accounts.add(account.id)
            key = entry["transaction_id"]
            updated.add(key)
            row = rows.get(key)
            amount = -money_minor(entry["amount"])
            currency = entry.get("iso_currency_code") or entry.get("unofficial_currency_code") or account.currency
            pending = rows.get(entry.get("pending_transaction_id"))
            if (pending and pending is not row and pending.pending and not entry.get("pending")
                    and pending.account_id == account.id and pending.currency == currency
                    and pending.amount < 0 and amount < 0):
                if row is None:
                    # Keep the local identity and all its foreign keys. A removal for the old
                    # provider ID can arrive on another page of this same sync.
                    row = rows.pop(pending.provider_id)
                    row.provider_id = key
                    rows[key] = row
                    pending = None
                elif pending.id:
                    replacements[pending.id] = row
            previous_text = (row.merchant, row.description, row.amount > 0) if row and not row.pending else None
            if not row:
                row = Transaction(profile_id=item.profile_id, item_id=item.id, provider_id=key)
                db.add(row)
                rows[key] = row
            row.account_id = account.id
            row.date = date.fromisoformat(entry["date"])
            row.merchant = (entry.get("merchant_name") or entry.get("name") or "Unknown merchant")[:250]
            row.description = entry.get("original_description") or entry.get("name") or row.merchant
            row.amount = amount
            row.currency = currency
            row.pending = bool(entry.get("pending"))
            apply_feed_categories(row, entry)
            if previous_text and previous_text != (row.merchant, row.description, row.amount > 0):
                assessment = db.get(AICategoryAssessment, row.id)
                if assessment:
                    db.delete(assessment)
            if pending and pending.category_source == "manual" and row.category_source != "manual":
                row.category_id = pending.category_id
                row.category_source = "manual"
                row.category_reason = None
            if pending and pending.id:
                if row.note is None:
                    row.note = pending.note
                row.merchant_override = row.merchant_override or pending.merchant_override
                row.review_status = row.review_status or pending.review_status
                if row.tags is None:
                    row.tags = pending.tags
                if not row.splits:
                    row.splits = [TransactionSplit(position=part.position, amount=part.amount,
                                                   category_id=part.category_id) for part in pending.splits]
                db.flush()
                for photo in db.scalars(select(TransactionPhoto).where(
                    TransactionPhoto.profile_id == item.profile_id, TransactionPhoto.transaction_id == pending.id,
                )):
                    photo.transaction_id = row.id
                for warranty in db.scalars(select(Warranty).where(
                    Warranty.profile_id == item.profile_id, Warranty.transaction_id == pending.id,
                )):
                    warranty.transaction_id = row.id
            if row.splits and sum(part.amount for part in row.splits) != row.amount:
                row.review_status = "needs_review"
            classify(row, rules, provider_choices)
        removed.update(entry["transaction_id"] for entry in page.get("removed", []))
    # Reapply improvements to older, unresolved imports on the next successful sync.
    for key, row in rows.items():
        if (key not in updated and key not in removed and row.category_source == "unassigned"
                and not row.pending and not row.splits and row.review_status != "reviewed"):
            classify(row, rules, provider_choices)
            if row.category_id:
                changed_accounts.add(row.account_id)
    db.flush()
    if pending_costs:
        from .reimbursements import reconcile_pending_purchases
        cancelled = {rows[key].id for key in removed if key in rows}
        changed = {row.id: (cost, replacements.get(row.id, row)) for row, cost in pending_costs.items()
                   if row.id in cancelled or row.id in replacements or -row.amount != cost}
        if changed:
            reconcile_pending_purchases(db, item.profile_id, changed, cancelled)
            db.flush()
    for key in removed:
        if key in rows:
            changed_accounts.add(rows[key].account_id)
            db.delete(rows[key])
    if changed_accounts:
        from .refunds import reconcile_refunds
        reconcile_refunds(db, item.profile_id, changed_accounts)


def sync_item(factory, plaid, item_id):
    with factory.begin() as db:
        profile_id = db.scalar(select(BankItem.profile_id).where(BankItem.id == item_id))
        if not profile_id:
            return False
        db.scalar(select(Profile).where(Profile.id == profile_id).with_for_update())
        item = db.scalar(select(BankItem).where(BankItem.id == item_id).with_for_update())
        if not item or item.environment != plaid.settings.plaid_environment or item.status == "disconnected":
            return False
        next_sync = item.next_sync_at if item.next_sync_at.tzinfo else item.next_sync_at.replace(tzinfo=timezone.utc)
        if item.status != "queued" and next_sync > now():
            return False
        token = plaid.open(item.token_ciphertext)
        try:
            accounts_data = plaid.call("/accounts/get", access_token=token)
            history = []
            complete = item.categories_backfilled
            if item.cursor and not complete:
                try:
                    history_pages, history_cursor = plaid.changes(token, None)
                    complete = bool(history_cursor)
                    history = [entry for page in history_pages for entry in [*page.get("added", []), *page.get("modified", [])]]
                except PlaidError as error:
                    if error.code != "TRANSACTIONS_SYNC_ITEM_LIMIT_EXCEEDED":
                        raise
                    dates = db.execute(select(func.min(Transaction.date), func.max(Transaction.date)).where(
                        Transaction.item_id == item.id, Transaction.provider_id.not_like("monarch:%"),
                    )).one()
                    if dates[0]:
                        history = plaid.transactions_between(token, *dates)
                    complete = True
            pages, cursor = plaid.changes(token, item.cursor)
            source = plaid.call("/item/get", access_token=token)
            status = (source.get("status") or {}).get("transactions") or {}
            liabilities = None
            item_products = source.get("item") or {}
            if plaid.settings.plaid_liabilities and "liabilities" in (item_products.get("products") or ()):
                try:
                    liabilities = plaid.call("/liabilities/get", access_token=token).get("liabilities")
                except PlaidError:
                    # A missing statement or unavailable optional product must not interrupt transaction sync.
                    pass
            with db.begin_nested():
                accounts = save_accounts(db, item, accounts_data["accounts"])
                save_liabilities(accounts, liabilities)
                persist_transactions(db, item, accounts, pages, history)
                item.categories_backfilled = complete or (not item.cursor and bool(cursor))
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
            "group": category.group, "tone": category.tone, "icon": category.icon}


def rule_json(rule):
    return {"id": rule.id, "categoryId": rule.category_id, "phrase": rule.phrase,
            "match": rule.match, "priority": rule.priority, "enabled": rule.enabled,
            "fromCorrection": rule.from_correction, "filters": rule.filters or {}}


def is_credit_card(account):
    return account.kind == "credit" and account.provider_subtype in {None, "credit card"}


def account_json(account, item):
    return {"id": account.id, "name": account.nickname or account.name, "institution": item.institution,
            "mask": account.mask or "", "kind": account.kind,
            "balance": account.balance, "currency": account.currency, "isCreditCard": is_credit_card(account),
            "isCrypto": account.provider_subtype in {"crypto exchange", "non-custodial wallet"},
            "isManual": item.environment == MANUAL_SOURCE, "archived": account.archived_at is not None,
            "country": account.country,
            **({"hasInvestmentFeed": True} if item.environment == "ibkr" or (
                item.environment == MANUAL_SOURCE and account.kind == "investment"
                and account.provider_subtype != "non-custodial wallet"
            ) else {})}


def transaction_json(row, *, include_import_details=False, conversion=None):
    refund_category = row.refund_category_id
    data = {"id": row.id, "accountId": row.account_id, "merchant": row.merchant_override or row.merchant, "description": row.description,
            "amount": row.amount, "currency": row.currency, "date": row.date.isoformat(),
            "categoryId": row.category_id, "categorySource": row.category_source, "categoryReason": row.category_reason,
            "pending": row.pending, "transfer": row.transfer}
    if refund_category is not None:
        data.update(categoryId=refund_category or None, categorySource="refund", categoryReason=None, splits=[])
    else:
        data["splits"] = [{"categoryId": part.category_id, "amount": part.amount} for part in row.splits]
    if include_import_details:
        data.update({"originalMerchant": row.merchant, "merchantOverride": row.merchant_override,
                     "reviewStatus": "needs_review" if needs_review(row) else row.review_status,
                     "tags": row.tags or []})
        if row.provider_id.startswith(MANUAL_ENTRY_PREFIX):
            data["canEditAmount"] = True
        if row.monarch_details is not None:
            data["monarchDetails"] = row.monarch_details
    if conversion is not None:
        data["displayValue"] = conversion.minor(row.amount, row.currency, row.date)
    return data
