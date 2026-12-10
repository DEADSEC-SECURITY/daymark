from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import and_, func, or_, select

from .db import MANUAL_SOURCE, Account, BalanceSnapshot, BankItem, InvestmentSnapshot, Transaction, now
from .fx import primary_conversion, reference_rates
from .ledger import transaction_json
from .manual_holdings import holding_value
from .recurring import list_series, upcoming
from .review import needs_review_condition
from .security import require_profile


def history(db, profile_id, today):
    accounts = {account.id: (account.currency, account.kind, environment) for account, environment in db.execute(
        select(Account, BankItem.environment).join(BankItem, Account.item_id == BankItem.id)
        .where(Account.profile_id == profile_id, Account.balance.is_not(None)))}
    required = defaultdict(set)
    for account_id, (currency, _, environment) in accounts.items():
        if environment != MANUAL_SOURCE:
            required[currency].add(account_id)
    start = today - timedelta(days=730)
    carried = select(BalanceSnapshot.account_id, func.max(BalanceSnapshot.date).label("date")).where(
        BalanceSnapshot.profile_id == profile_id, BalanceSnapshot.date < start, BalanceSnapshot.source == MANUAL_SOURCE,
    ).group_by(BalanceSnapshot.account_id).subquery()
    rows = db.scalars(select(BalanceSnapshot).outerjoin(carried, and_(
        carried.c.account_id == BalanceSnapshot.account_id, carried.c.date == BalanceSnapshot.date,
    )).where(
        BalanceSnapshot.profile_id == profile_id,
        or_(BalanceSnapshot.date.between(start, today), carried.c.account_id.is_not(None)),
    ).order_by(BalanceSnapshot.date, BalanceSnapshot.account_id))
    days = defaultdict(list)
    for row in rows:
        if row.account_id in accounts and accounts[row.account_id][0] == row.currency:
            days[row.date].append(row)
    series = defaultdict(list)
    seen = defaultdict(dict)
    for day, daily in sorted(days.items()):
        changed = set()
        for row in daily:
            _, kind, _ = accounts[row.account_id]
            seen[row.currency][row.account_id] = -row.balance if kind in {"credit", "loan"} else row.balance
            changed.add(row.currency)
        for currency in sorted(changed):
            balances = seen[currency]
            if day >= start and required[currency] <= balances.keys():
                series[currency].append({"date": day, "balance": sum(balances.values())})
    return series


def converted_total(values, rates, base):
    amount = sum((Decimal(balance) * rates[base] / rates[currency] for currency, balance in values.items()), Decimal(0))
    return int(amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def current_accounts(db, profile_id):
    # Read the balance and the holdings already included in it in the same query.
    return db.execute(select(Account.id, Account.currency, Account.kind, Account.balance, InvestmentSnapshot.holdings)
        .select_from(Account).join(BankItem, BankItem.id == Account.item_id)
        .outerjoin(InvestmentSnapshot, and_(InvestmentSnapshot.profile_id == Account.profile_id,
                                          InvestmentSnapshot.account_id == Account.id,
                                          Account.kind == "investment", BankItem.environment == MANUAL_SOURCE))
        .where(Account.profile_id == profile_id, Account.balance.is_not(None))).all()


def holding_asset_splits(accounts):
    """Separate identifiable physical holdings in the currency used by their account balance."""
    splits = {}
    for account_id, _, _, _, holdings in accounts:
        physical = vehicles = 0
        for row in holdings or ():
            kind = row.get("assetType")
            if kind in {"motorcycle", "rv"}:
                vehicles += holding_value(row)
            elif kind in {"coin", "trading_card", "watch", "real_estate", "physical"} or row.get("pricing") == "metal":
                physical += holding_value(row)
        if physical or vehicles:
            splits[account_id] = {"physical": physical, "vehicles": vehicles}
    return splits


def combined_net_worth(accounts, today, native_history, base, native_splits):
    assets, liabilities = defaultdict(int), defaultdict(int)
    currencies, non_vehicle_currencies = set(), set()
    for _, currency, kind, balance, _ in accounts:
        currencies.add(currency)
        if kind != "car":
            non_vehicle_currencies.add(currency)
        group = liabilities if kind in {"credit", "loan"} else assets
        group[currency] += balance
    if not currencies or currencies == {base}:
        return None

    rate_currencies = currencies | {base}
    table = reference_rates(today)
    current = table.reference(today, rate_currencies)
    if current is None:
        return None
    rate_date, rates = current
    cash = converted_total(assets, rates, base)
    cards = converted_total(liabilities, rates, base)
    account_balances = {key: converted_total({currency: balance}, rates, base)
                        for key, currency, _, balance, _ in accounts}
    asset_splits = {}
    for key, currency, _, _, _ in accounts:
        if split := native_splits.get(key):
            physical = converted_total({currency: split["physical"]}, rates, base)
            # Convert the two holdings totals together so their split cannot create an extra cent.
            allocated = converted_total({currency: sum(split.values())}, rates, base)
            asset_splits[key] = {"physical": physical, "vehicles": allocated - physical}

    changes = defaultdict(dict)
    for currency in currencies:
        for point in native_history.get(currency, []):
            changes[point["date"]][currency] = point["balance"]
    balances, points = {}, []
    for day, daily in sorted(changes.items()):
        balances.update(daily)
        # A newly tracked car in its own currency starts contributing on its first valuation date.
        if non_vehicle_currencies <= balances.keys():
            reference = table.reference(day, balances.keys() | {base})
            if reference:
                points.append({"date": day, "balance": converted_total(balances, reference[1], base)})
    return {"currency": base, "cash": cash, "cards": cards, "netWorth": cash - cards,
            "rateDate": rate_date, "history": points, "accountBalances": account_balances, "assetSplits": asset_splits}


def mount_overview_routes(app, Database, ReadUser):
    @app.get("/api/profiles/{profile_id}/overview-insights")
    def insights(profile_id: str, db: Database, user: ReadUser):
        profile = require_profile(db, user, profile_id)
        today = now().date()
        native_history = history(db, profile_id, today)
        accounts = current_accounts(db, profile_id)
        native_splits = holding_asset_splits(accounts)
        conversion = primary_conversion(user, today)
        events = upcoming(list_series(db, profile_id), today, today + timedelta(days=30))[:5]
        if conversion:
            events = [{**event, "displayValue": conversion.minor(event["amount"], event["currency"], event["date"])}
                      for event in events]
        result = {"history": native_history, "assetSplits": native_splits,
                  "combined": combined_net_worth(accounts, today, native_history, user.primary_currency, native_splits),
                  "events": events, "review": None}
        if profile.owner_id == user.id:
            conditions = (Transaction.profile_id == profile_id, needs_review_condition())
            count = db.scalar(select(func.count()).select_from(Transaction).where(*conditions))
            rows = db.scalars(select(Transaction).where(*conditions)
                              .order_by(Transaction.date.desc(), Transaction.id).limit(4))
            result["review"] = {"count": count, "rows": [transaction_json(row, include_import_details=True, conversion=conversion) for row in rows]}
        return result
