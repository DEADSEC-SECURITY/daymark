"""Persist optional position summaries and executions from IBKR’s activity report."""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException, Query
from sqlalchemy import and_, or_, select

from .db import MANUAL_SOURCE, Account, BankItem, InvestmentSnapshot, InvestmentTrade
from .security import require_profile


def number(row, *names, required=False):
    value = next((row.get(name) for name in names if row.get(name) not in (None, "", "N/A", "--")), None)
    if value is None and not required:
        return None
    try:
        amount = Decimal(value)
        if not amount.is_finite() or amount.adjusted() > 15 or amount.as_tuple().exponent < -12:
            raise ValueError("Invalid investment amount")
    except (InvalidOperation, TypeError):
        raise ValueError("Invalid investment amount") from None
    return format(amount, "f")


def instrument(row):
    symbol = (row.get("symbol") or row.get("description") or "").strip()
    currency = row.get("currency", "")
    if not symbol or len(currency) != 3 or not currency.isascii() or not currency.isalpha() or not currency.isupper():
        raise ValueError("Missing investment instrument or currency")
    return {"symbol": symbol[:80], "description": (row.get("description") or "")[:250], "currency": currency}


def positions(rows):
    result = {}
    for row in rows:
        if row.get("levelOfDetail", "").upper() not in ("", "SUMMARY") or row.get("model", "").upper() not in ("", "ALL", "TOTAL"):
            continue
        details = instrument(row)
        identity = row.get("conid") or details["symbol"]
        key = f"{identity}:{details['currency']}:{row.get('side', '').upper()}"
        position = {"id": key, **details, "quantity": number(row, "position", "quantity", required=True),
                    "quote": number(row, "markPrice"), "marketValue": number(row, "positionValue", required=True),
                    "costBasis": number(row, "costBasisMoney"),
                    "unrealizedPnl": number(row, "fifoPnlUnrealized", "unrealizedPnl")}
        if key in result and result[key] != position:
            raise ValueError("Conflicting holding summaries")
        result[key] = position
    if rows and not result:
        raise ValueError("Open Positions requires Summary detail")
    return sorted(result.values(), key=lambda position: (position["symbol"], position["id"]))


def report_day(text):
    """The date in a report's date or date-and-time value, such as `20260105;093000`."""
    return date.fromisoformat(re.split("[;T, ]", (text or "").strip(), maxsplit=1)[0])


def closed_lots(rows, details):
    """The purchases a sale closed, oldest first, or None when the rows do not account for the whole sale."""
    try:
        # A wash sale carries its holding period over, so that date wins over the day the lot was opened.
        lots = [{"opened": report_day(row.get("holdingPeriodDateTime") or row.get("openDateTime")).isoformat(),
                 "quantity": number(row, "quantity", required=True).lstrip("-"),
                 "realizedPnl": number(row, "fifoPnlRealized", "realizedPnl")} for row in rows
                if (row.get("symbol") or details["symbol"]).strip()[:80] == details["symbol"]]
    except ValueError:
        return None
    if len(lots) > 500 or sum(Decimal(lot["quantity"]) for lot in lots) != abs(Decimal(details["quantity"])):
        return None
    return sorted(lots, key=lambda lot: lot["opened"])


def executions(rows, statement_day):
    result, lot_rows, latest = {}, {}, None
    for row in rows:
        level = row.get("levelOfDetail", "").upper()
        if row.tag == "Lot" or level in ("LOT", "CLOSED_LOT", "CLOSED_LOTS"):
            # A Closed Lots row follows the execution that closed it.
            if latest is not None:
                lot_rows[latest].append(row)
            continue
        if level not in ("", "EXECUTION", "EXECUTIONS"):
            continue
        key = row.get("tradeID") or row.get("ibExecID") or row.get("transactionID")
        side = row.get("buySell", "").upper()
        if not key or len(key) > 128 or side not in {"BUY", "SELL"}:
            raise ValueError("Missing trade ID or side")
        day = report_day(row.get("tradeDate") or row.get("dateTime"))
        if day > statement_day:
            raise ValueError("Trade is after the report")
        details = {"id": key, **instrument(row), "side": side,
                   "quantity": number(row, "quantity", required=True),
                   "price": number(row, "tradePrice", required=True), "netCash": number(row, "netCash"),
                   "realizedPnl": number(row, "fifoPnlRealized", "realizedPnl"), "statementDate": statement_day.isoformat()}
        trade = (day, details)
        if key in result and result[key] != trade:
            raise ValueError("Conflicting trade executions")
        result[key] = trade
        latest, lot_rows[key] = key, []
    if rows and not result:
        raise ValueError("Trades requires Executions detail")
    for key, found in lot_rows.items():
        # Lots are optional detail. Rows that do not add up are dropped, and the trade is kept.
        lots = closed_lots(found, result[key][1]) if found else None
        if lots:
            result[key][1]["lots"] = lots
    return result


def sections(document, accounts):
    reports = defaultdict(dict)
    for statement in document.findall("./FlexStatements/FlexStatement"):
        parent_account = statement.get("accountId")
        for section, tag in (("OpenPositions", "OpenPosition"), ("Trades", "Trade")):
            node = statement.find(section)
            if node is None:
                continue
            rows_by_account = defaultdict(list)
            # Closed lots are `Lot` rows beside the trades, and their order ties each one to its trade.
            for row in ([row for row in node if row.tag in ("Trade", "Lot")] if section == "Trades" else node.findall(tag)):
                account = row.get("accountId") or parent_account
                if account in accounts:
                    rows_by_account[account].append(row)
            # An omitted section does not erase the last complete account snapshot.
            if not len(node) and parent_account in accounts:
                rows_by_account[parent_account] = []
            for account, rows in rows_by_account.items():
                reports[account].setdefault(section, []).extend(rows)
    return reports


def save_trades(db, account, trades):
    keys = list(trades)
    scope = (InvestmentTrade.profile_id == account.profile_id, InvestmentTrade.account_id == account.id)
    for offset in range(0, len(keys), 500):
        batch = keys[offset:offset + 500]
        existing = {row.provider_id: row for row in db.scalars(select(InvestmentTrade).where(
            *scope, InvestmentTrade.provider_id.in_(batch)))}
        for key in batch:
            day, details = trades[key]
            row = existing.get(key)
            kept = row.details.get("lots") if row is not None else None
            if kept and "lots" not in details and row.details.get("quantity") == details["quantity"]:
                # A later report without Closed Lots does not forget the purchase dates already read.
                details = {**details, "lots": kept}
            if row is None:
                db.add(InvestmentTrade(profile_id=account.profile_id, account_id=account.id,
                                       provider_id=key, date=day, details=details))
            elif row.details["statementDate"] <= details["statementDate"]:
                row.date, row.details = day, details


def save_investments(db, document, accounts, valuations):
    report_dates = {}
    for row in valuations:
        report_dates[row.account] = max(report_dates.get(row.account, row.day), row.day)
    for key, blocks in sections(document, report_dates).items():
        account = accounts[key]
        day = report_dates[key]
        state = db.get(InvestmentSnapshot, (account.profile_id, account.id))
        if state is None:
            state = InvestmentSnapshot(profile_id=account.profile_id, account_id=account.id)
            db.add(state)
        errors = []
        if "OpenPositions" in blocks and (state.holdings_date is None or day >= state.holdings_date):
            try:
                state.holdings = positions(blocks["OpenPositions"])
                state.holdings_date = day
            except ValueError:
                errors.append("holdings")
        if "Trades" in blocks:
            try:
                trades = executions(blocks["Trades"], day)
                save_trades(db, account, trades)
                state.trades_through = max(state.trades_through or day, day)
            except ValueError:
                errors.append("trades")
        state.report_issue = ",".join(errors) or None


def mount_investments(app, Database, ReadUser):
    @app.get("/api/profiles/{profile_id}/accounts/{account_id}/investments")
    def read(profile_id: str, account_id: str, db: Database, user: ReadUser, offset: int = Query(0, ge=0)):
        require_profile(db, user, profile_id, owner=True)
        account = db.scalar(select(Account).join(BankItem, BankItem.id == Account.item_id).where(
            Account.id == account_id, Account.profile_id == profile_id, or_(
                BankItem.environment == "ibkr", and_(BankItem.environment == MANUAL_SOURCE,
                    Account.kind == "investment", Account.provider_subtype.is_(None)),
            )))
        if account is None:
            raise HTTPException(404, "Investment account not found")
        state = db.get(InvestmentSnapshot, (profile_id, account_id))
        rows = list(db.scalars(select(InvestmentTrade).where(
            InvestmentTrade.profile_id == profile_id, InvestmentTrade.account_id == account_id,
        ).order_by(InvestmentTrade.date.desc(), InvestmentTrade.provider_id.desc()).offset(offset).limit(51)))
        return {"holdingsDate": state.holdings_date if state else None, "holdings": state.holdings if state else None,
                "tradesThrough": state.trades_through if state else None,
                "reportIssue": state.report_issue if state else None, "hasMoreTrades": len(rows) > 50,
                "trades": [{**row.details, "date": row.date} for row in rows[:50]]}
