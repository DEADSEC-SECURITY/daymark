from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from http.client import HTTPException as UpstreamError, HTTPSConnection
import json
import re
from urllib.parse import urlencode, urlsplit

from fastapi import HTTPException, Query
from sqlalchemy import and_, func, or_, select

from .db import MANUAL_SOURCE, Account, BalanceSnapshot, BankItem, InvestmentSnapshot, InvestmentTrade, now
from .manual_holdings import is_manual_investment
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


def portfolio(db, profile_id, accounts, manual_ids):
    if not accounts:
        return {"balances": [], "history": {}, "holdings": [], "coverage": [],
                "realized": {}, "unrealized": {}, "tradeCount": 0, "earliestTrade": None}
    ids = [account.id for account in accounts]
    names = {account.id: account.nickname or account.name for account in accounts}
    state = {row.account_id: row for row in db.scalars(select(InvestmentSnapshot).where(
        InvestmentSnapshot.profile_id == profile_id, InvestmentSnapshot.account_id.in_(ids)))}
    holdings = [{**holding, "account": key, "accountName": names[key], "asOf": holding.get("valuationDate", snap.holdings_date)}
                for key, snap in state.items() for holding in (snap.holdings or [])]
    trades = list(db.scalars(select(InvestmentTrade).where(
        InvestmentTrade.profile_id == profile_id, InvestmentTrade.account_id.in_(ids))))
    series = value_history(db, profile_id, accounts, manual_ids)
    return {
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


def company_profile(symbol, currency, api_key):
    # Query one public ticker, without sending position sizes, account IDs or balances.
    client = HTTPSConnection("financialmodelingprep.com", timeout=5)
    try:
        client.request("GET", "/stable/profile?" + urlencode({"symbol": symbol, "apikey": api_key}),
                       headers={"Accept": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            return None
        rows = json.loads(response.read(512 * 1024))
    except (UpstreamError, OSError, ValueError):
        return None
    finally:
        client.close()
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict) or row.get("symbol") != symbol or row.get("currency") != currency:
            continue
        result = {key: row[key][:4000] for key in ("companyName", "sector", "industry", "exchangeFullName",
                  "description", "country", "ceo") if isinstance(row.get(key), str) and row[key].strip()}
        try:
            website = urlsplit(row.get("website") or "")
            if website.scheme == "https" and website.hostname and not website.username:
                result["website"] = website.geturl()
        except (ValueError, TypeError, AttributeError):
            pass
        return result if result.get("companyName") else None
    return None


def mount_portfolio(app, Database, ReadUser, settings):
    @app.get("/api/profiles/{profile_id}/investments")
    def investments(profile_id: str, db: Database, user: ReadUser, account: str | None = Query(None, max_length=36)):
        require_profile(db, user, profile_id, owner=True)
        accounts = brokerage_accounts(db, profile_id)
        selected = [row for row, _ in accounts if account is None or row.id == account]
        if account is not None and not selected:
            raise HTTPException(404, "Investment account not found")
        return {"accounts": [{"id": row.id, "name": row.nickname or row.name, "manual": manual} for row, manual in accounts],
                **portfolio(db, profile_id, selected, {row.id for row, manual in accounts if manual})}

    @app.get("/api/profiles/{profile_id}/investments/company")
    def company(profile_id: str, db: Database, user: ReadUser,
                symbol: str = Query(min_length=1, max_length=24), currency: str = Query(pattern=r"^[A-Z]{3}$")):
        require_profile(db, user, profile_id, owner=True)
        if not settings.fmp_api_key:
            return {"status": "unconfigured", "profile": None}
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,23}", symbol):
            return {"status": "unavailable", "profile": None}
        result = company_profile(symbol, currency, settings.fmp_api_key.get_secret_value())
        return {"status": "available" if result else "unavailable", "profile": result}
