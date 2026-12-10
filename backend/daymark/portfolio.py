from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

from fastapi import HTTPException, Query
from sqlalchemy import and_, func, or_, select

from .db import MANUAL_SOURCE, Account, BalanceSnapshot, BankItem, InvestmentSnapshot, InvestmentTrade, now
from .fx import CurrencyConversion
from .manual_holdings import is_manual_investment
from .market_credentials import finnhub_key
from .market_prices import SYMBOL, company_profile
from .market_research import FRESH_FOR, company_cache, peer_snapshots, research_instrument, search_cache, serialize_company, utc
from .security import require_profile


def brokerage_accounts(db, profile_id):
    rows = db.execute(select(Account, BankItem.environment).join(BankItem, BankItem.id == Account.item_id).where(
        Account.profile_id == profile_id, BankItem.environment.in_(("ibkr", MANUAL_SOURCE)),
    ).order_by(Account.name, Account.id))
    return [(account, environment == MANUAL_SOURCE) for account, environment in rows
            if environment == "ibkr" or is_manual_investment(account)]


def value_history(db, profile_id, accounts, manual_ids):
    currency_by_account = {}
    required = defaultdict(set)
    for account in accounts:
        currency_by_account[account.id] = account.currency
        if account.id not in manual_ids:
            required[account.currency].add(account.id)
    if not accounts:
        return {}
    today = now().date()
    start = today - timedelta(days=365)
    previous = select(BalanceSnapshot.account_id, func.max(BalanceSnapshot.date).label("day")).where(
        BalanceSnapshot.profile_id == profile_id, BalanceSnapshot.account_id.in_(manual_ids), BalanceSnapshot.date < start,
    ).group_by(BalanceSnapshot.account_id).subquery()
    rows = db.scalars(select(BalanceSnapshot).outerjoin(previous, and_(
        BalanceSnapshot.account_id == previous.c.account_id, BalanceSnapshot.date == previous.c.day,
    )).where(
        BalanceSnapshot.profile_id == profile_id, BalanceSnapshot.account_id.in_([account.id for account in accounts]),
        or_(BalanceSnapshot.date.between(start, today), previous.c.account_id.is_not(None)),
    ).order_by(BalanceSnapshot.date, BalanceSnapshot.account_id))
    daily = defaultdict(dict)
    for row in rows:
        if currency_by_account[row.account_id] == row.currency:
            daily[row.currency, max(start, row.date)][row.account_id] = row.balance
    series = defaultdict(list)
    manual_balances, broker_balances = defaultdict(dict), defaultdict(dict)
    for (currency, day), balances in daily.items():
        manual_today = {key: balance for key, balance in balances.items() if key in manual_ids}
        manual_balances[currency].update(manual_today)
        has_statement = required[currency] <= balances.keys()
        if has_statement:
            broker_balances[currency] = {key: balances[key] for key in required[currency]}
        if has_statement or (manual_today and broker_balances[currency]):
            series[currency].append({
                "date": day, "balance": sum(broker_balances[currency].values()) + sum(manual_balances[currency].values()),
            })
    return dict(series)


def gains(rows, field):
    amounts = defaultdict(Decimal)
    for row in rows:
        if row.get(field) is not None:
            amounts[row["currency"]] += Decimal(row[field])
    return {currency: format(amount, "f") for currency, amount in sorted(amounts.items())}


def primary_history(series, conversion, required_currencies):
    if not required_currencies <= series.keys():
        return []
    daily = defaultdict(dict)
    for currency, points in series.items():
        for point in points:
            daily[point["date"]][currency] = point["balance"]
    balances, history = {}, []
    for day, updates in sorted(daily.items()):
        balances.update(updates)
        if not series.keys() <= balances.keys():
            continue
        amounts = [conversion.value(value, source, day) for source, value in balances.items()]
        if all(amount is not None for amount in amounts):
            total = sum((amount[0] for amount in amounts), Decimal(0))
            history.append({"date": day, "balance": int(total.quantize(1, rounding=ROUND_HALF_UP))})
    return history


def primary_gains(rows, conversion):
    amounts = []
    for currency, value, day in rows:
        if value is not None:
            amounts.append(conversion.value(value, currency, day))
    if any(amount is None for amount in amounts):
        return None
    total = sum((amount[0] for amount in amounts), Decimal(0))
    return {conversion.currency: format(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")} if amounts else {}


def primary_holdings(rows, conversion):
    for row in rows:
        source = row["currency"]
        recorded = row.get("valuationDate") or row["asOf"]
        day = date.fromisoformat(recorded) if isinstance(recorded, str) else recorded or conversion.today
        original = row.get("originalValue")
        display = {}
        for field in ("marketValue", "quote", "costBasis", "unrealizedPnl"):
            if row.get(field) is None:
                display[field] = None
                continue
            if original and field in ("quote", "marketValue"):
                value = Decimal(original["amount"])
                if field == "marketValue":
                    value *= Decimal(row["quantity"])
                amount = conversion.value(value, original["currency"], date.fromisoformat(original["recordedAt"][:10]))
            else:
                amount = conversion.value(row[field], source, day)
            display[field] = format(amount[0].quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP), "f") if amount else None
        if display["marketValue"] is not None:
            row["display"] = {"currency": conversion.currency, **display}
        yield source, row.get("unrealizedPnl"), day


def portfolio(db, profile_id, accounts, manual_ids, conversion=None):
    if not accounts:
        return {"balances": [], "history": {}, "holdings": [], "coverage": [],
                "realized": {}, "unrealized": {}, "tradeCount": 0, "earliestTrade": None}
    ids = [account.id for account in accounts]
    names = {account.id: account.nickname or account.name for account in accounts}
    state = {row.account_id: row for row in db.scalars(select(InvestmentSnapshot).where(
        InvestmentSnapshot.profile_id == profile_id, InvestmentSnapshot.account_id.in_(ids)))}
    holdings = holding_positions(state, names)
    trades = list(db.scalars(select(InvestmentTrade).where(
        InvestmentTrade.profile_id == profile_id, InvestmentTrade.account_id.in_(ids))))
    series = value_history(db, profile_id, accounts, manual_ids)
    result = {
        "balances": [{"currency": currency, **points[-1]} for currency, points in sorted(series.items()) if points],
        "history": series, "holdings": sorted(holdings, key=lambda h: (h["symbol"], h["accountName"], h["id"])),
        "coverage": [{"account": account.id, "name": names[account.id], "manual": account.id in manual_ids,
                      "holdingsDate": state[account.id].holdings_date if account.id in state else None,
                      "tradesThrough": state[account.id].trades_through if account.id in state else None,
                      "issue": state[account.id].report_issue if account.id in state else None} for account in accounts],
        "unrealized": gains(holdings, "unrealizedPnl"),
        "realized": gains((trade.details for trade in trades), "realizedPnl"),
        "tradeCount": len(trades), "earliestTrade": min((trade.date for trade in trades), default=None),
    }
    if conversion:
        unrealized = primary_gains(primary_holdings(holdings, conversion), conversion)
        realized = primary_gains(((trade.details["currency"], trade.details.get("realizedPnl"), trade.date)
                                  for trade in trades), conversion)
        result["display"] = {
            "currency": conversion.currency,
            "history": primary_history(series, conversion, {account.currency for account in accounts if account.balance is not None}),
            "unrealized": unrealized,
            "realized": realized,
        }
    return result


def holding_positions(state, names):
    return [{**holding, "account": key, "accountName": names[key],
             "asOf": holding.get("valuationDate", snap.holdings_date)}
            for key, snap in state.items() for holding in (snap.holdings or [])]


def held_research_instruments(db):
    snapshots = db.scalars(select(InvestmentSnapshot).join(Account, and_(
        Account.id == InvestmentSnapshot.account_id, Account.profile_id == InvestmentSnapshot.profile_id,
    )).join(BankItem, BankItem.id == Account.item_id).where(or_(
        BankItem.environment == "ibkr", and_(BankItem.environment == MANUAL_SOURCE, Account.kind == "investment"),
    )))
    return {instrument for snapshot in snapshots for row in snapshot.holdings or []
            if (instrument := research_instrument(row)) is not None}


def mount_portfolio(app, Database, ReadUser, settings):
    @app.get("/api/profiles/{profile_id}/investments")
    def investments(profile_id: str, db: Database, user: ReadUser, account: str | None = Query(None, max_length=36)):
        require_profile(db, user, profile_id, owner=True)
        accounts = brokerage_accounts(db, profile_id)
        selected = [row for row, _ in accounts if account is None or row.id == account]
        if account is not None and not selected:
            raise HTTPException(404, "Investment account not found")
        return {"accounts": [{"id": row.id, "name": row.nickname or row.name, "manual": manual} for row, manual in accounts],
                **portfolio(db, profile_id, selected, {row.id for row, manual in accounts if manual},
                            CurrencyConversion(user.primary_currency, now().date()))}

    @app.get("/api/profiles/{profile_id}/investments/company")
    def company(profile_id: str, db: Database, user: ReadUser,
                symbol: str = Query(min_length=1, max_length=24), currency: str = Query(pattern=r"^[A-Z]{3}$")):
        require_profile(db, user, profile_id, owner=True)
        api_key = finnhub_key(db, settings)
        if not api_key:
            return {"status": "unconfigured", "profile": None}
        result = company_profile(symbol, currency, api_key) if re.fullmatch(SYMBOL, symbol) else None
        return {"status": "available" if result else "unavailable", "profile": result}

    @app.get("/api/profiles/{profile_id}/investments/research")
    def research(profile_id: str, db: Database, user: ReadUser,
                 symbol: str = Query(min_length=1, max_length=24), currency: str = Query(pattern=r"^[A-Z]{3}$")):
        require_profile(db, user, profile_id, owner=True)
        if not re.fullmatch(SYMBOL, symbol):
            return {"status": "unavailable", "profile": None, "positions": []}
        accounts = {row.id: row.nickname or row.name for row, _ in brokerage_accounts(db, profile_id)}
        state = {row.account_id: row for row in db.scalars(select(InvestmentSnapshot).where(
            InvestmentSnapshot.profile_id == profile_id, InvestmentSnapshot.account_id.in_(accounts)))}
        positions = [row for row in holding_positions(state, accounts) if research_instrument(row) == (symbol, currency)]
        api_key = finnhub_key(db, settings)
        row = company_cache(db, symbol, currency, api_key if not positions else None)
        result = serialize_company(row, configured=bool(api_key), held=bool(positions))
        return {**result, "positions": positions, "peerSnapshots": peer_snapshots(db, currency, result.get("peers", []))}

    @app.get("/api/profiles/{profile_id}/investments/company-search")
    def company_search(profile_id: str, db: Database, user: ReadUser, query: str = Query(min_length=1, max_length=80)):
        require_profile(db, user, profile_id, owner=True)
        query = " ".join(query.casefold().split())
        if not query:
            return {"matches": [], "stale": False}
        api_key = finnhub_key(db, settings)
        row = search_cache(db, query, api_key)
        if row is not None and row.payload is not None:
            return {**row.payload, "stale": utc(row.refreshed_at) + FRESH_FOR <= now()}
        raise HTTPException(503, "Company search is temporarily unavailable." if api_key else
                            "Company search requires a Finnhub key in Daymark Admin.")
