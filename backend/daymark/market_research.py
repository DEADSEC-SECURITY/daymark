"""Public Finnhub research shared across profiles, with a durable refresh window."""

import math
import re
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from time import monotonic
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from . import market_prices as market
from .db import MarketResearchCache, now

FRESH_FOR = timedelta(hours=24)
RETRY_AFTER = timedelta(minutes=15)
RESEARCH_ZONE = "America/New_York"
MARKET_ZONE = ZoneInfo(RESEARCH_ZONE)
CURRENCY = re.compile(r"[A-Z]{3}")


def research_instrument(row):
    if row.get("pricing") and (row["pricing"] != "market" or row.get("assetType") != "equity"):
        return None
    symbol, currency = row.get("symbol") or "", row.get("marketUnit") or row.get("currency") or ""
    if re.fullmatch(market.SYMBOL, symbol) and CURRENCY.fullmatch(currency):
        return symbol, currency
    return None


def utc(stamp):
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def reusable(row, at, nightly):
    if row is None:
        return False
    expires = utc(row.expires_at) if row.expires_at is not None else None
    refreshed = utc(row.refreshed_at) if row.refreshed_at is not None else None
    if nightly is None:
        return expires is not None and expires > at
    if refreshed is not None and refreshed.astimezone(MARKET_ZONE).date() >= nightly:
        return True
    return expires is not None and expires > at and (refreshed is None or expires != refreshed + FRESH_FOR)


def cached(db, key, fetch=None, *, nightly=None):
    row = db.get(MarketResearchCache, key)
    if fetch is None or reusable(row, now(), nightly):
        return row

    # Serialize refreshes across API and Celery processes, including the first miss. SQLite's
    # write transaction provides the same exclusion in local deployments and tests.
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
    db.execute(insert(MarketResearchCache).values(key=key).on_conflict_do_nothing(index_elements=["key"]))
    row = db.scalar(select(MarketResearchCache).where(MarketResearchCache.key == key)
                    .with_for_update().execution_options(populate_existing=True))
    if reusable(row, now(), nightly):
        db.commit()
        return row

    try:
        payload = fetch(row.payload or {})
    except market.MarketUnavailable:
        row.expires_at = now() + RETRY_AFTER
    else:
        row.refreshed_at = now()
        row.expires_at = row.refreshed_at + FRESH_FOR
        row.payload = payload
    db.commit()
    return row


def company_cache(db, symbol, currency, api_key=None, *, nightly=None):
    def fetch(previous):
        return company_research(api_key, symbol, currency, previous)

    return cached(db, f"company:{currency}:{symbol}", fetch if api_key else None, nightly=nightly)


def peer_snapshots(db, currency, peers):
    keys = {f"company:{currency}:{symbol}": symbol for symbol in peers}
    if not keys:
        return {}
    result = {}
    for row in db.scalars(select(MarketResearchCache).where(MarketResearchCache.key.in_(keys))):
        payload = row.payload or {}
        profile = payload.get("profile") or {}
        if profile:
            metrics = payload.get("metrics") or {}
            result[keys[row.key]] = {"name": profile["companyName"], "pe": metrics.get("peTTM"), "ps": metrics.get("psTTM")}
    return result


def search_cache(db, query, api_key=None):
    def fetch(_):
        return {"matches": market.search_symbols(api_key, query, "equity", "USD")}

    key = "search:" + sha256(query.encode()).hexdigest()
    return cached(db, key, fetch if api_key else None)


def serialize_company(row, *, configured, held):
    if row is not None and row.payload is not None:
        status = "available" if row.payload.get("profile") else row.payload.get("status", "unavailable")
        return {"status": status,
                "profile": None, **row.payload, "updatedAt": utc(row.refreshed_at),
                "stale": utc(row.refreshed_at) + FRESH_FOR <= now()}
    return {"status": ("unconfigured" if not configured else "pending" if held and row is None
                       else "temporary"), "profile": None}


def numeric(value):
    if isinstance(value, (bool, str)) or value is None:
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def date_value(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        return None


def dated_rows(rows, fields, period="period", limit=8):
    result = {}
    for row in rows:
        if isinstance(row, dict) and (day := date_value(row.get(period))):
            values = {field: value for field in fields if (value := numeric(row.get(field))) is not None}
            if values:
                result[day] = {"date": day, **values}
    return sorted(result.values(), key=lambda row: row["date"], reverse=True)[:limit]


def news_rows(rows):
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            url = urlsplit(row.get("url") or "")
            stamp = row["datetime"]
            if url.scheme != "https" or not url.hostname or url.username is not None or type(stamp) is not int:
                continue
            published = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
        except (KeyError, OverflowError, OSError, TypeError, ValueError, AttributeError):
            continue
        headline, source = row.get("headline"), row.get("source")
        if isinstance(headline, str) and headline.strip():
            result[url.geturl()] = {"url": url.geturl(), "headline": headline[:240], "publishedAt": published,
                                    "publisher": source[:80] if isinstance(source, str) else ""}
    return sorted(result.values(), key=lambda row: row["publishedAt"], reverse=True)[:12]


REPORTED_CONCEPTS = {
    "RevenueFromContractWithCustomerExcludingAssessedTax": "revenue",
    "SalesRevenueNet": "revenue",
    "Revenues": "revenue",
    "NetIncomeLoss": "netIncome",
    "GrossProfit": "grossProfit",
    "OperatingIncomeLoss": "operatingIncome",
    "Assets": "assets",
    "Liabilities": "liabilities",
    "StockholdersEquity": "equity",
    "NetCashProvidedByUsedInOperatingActivities": "operatingCash",
    "PaymentsToAcquirePropertyPlantAndEquipment": "capitalSpending",
    "CostOfRevenue": "costOfRevenue",
    "CostOfGoodsAndServicesSold": "costOfRevenue",
    "ResearchAndDevelopmentExpense": "researchExpense",
    "SellingGeneralAndAdministrativeExpense": "sellingExpense",
    "AssetsCurrent": "currentAssets",
    "LiabilitiesCurrent": "currentLiabilities",
    "CashAndCashEquivalentsAtCarryingValue": "cash",
    "LongTermDebtCurrent": "currentDebt",
    "LongTermDebtNoncurrent": "longTermDebt",
    "PaymentsOfDividends": "cashDividends",
    "PaymentsOfDividendsCommonStock": "cashDividends",
    "PaymentsForRepurchaseOfCommonStock": "buybacks",
}


def reported_rows(rows):
    reports = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("report"), dict):
            continue
        day = date_value(str(row.get("endDate", ""))[:10])
        if not day:
            continue
        amounts = {}
        for section in ("ic", "bs", "cf"):
            facts = row["report"].get(section)
            if not isinstance(facts, list):
                continue
            for fact in facts:
                if not isinstance(fact, dict):
                    continue
                concept = str(fact.get("concept") or "").replace(":", "_")
                key = REPORTED_CONCEPTS.get(concept.removeprefix("us-gaap_")) if concept.startswith("us-gaap_") else None
                currency = str(fact.get("unit") or "").upper()
                value = numeric(fact.get("value"))
                if key and CURRENCY.fullmatch(currency) and value is not None:
                    amounts.setdefault(key, {"value": value, "currency": currency})
        if amounts:
            reports.setdefault(day, {"date": day, "amounts": amounts})
    return sorted(reports.values(), key=lambda row: row["date"], reverse=True)[:5]


def ownership_rows(rows):
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name, shares = row.get("name"), numeric(row.get("share"))
        filing = date_value(row.get("filingDate"))
        if isinstance(name, str) and name.strip() and shares is not None and shares > 0:
            result.append({"name": name[:150], "shares": shares, "date": filing})
    return sorted(result, key=lambda row: row["shares"], reverse=True)[:8]


def executive_rows(rows):
    result = []
    for row in rows[:20]:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"].strip():
            continue
        currency = str(row.get("currency") or "").upper()
        result.append({"name": row["name"][:140], "title": str(row.get("title") or "")[:160],
                       "since": str(row.get("since") or "")[:25],
                       "compensation": numeric(row.get("compensation")) if CURRENCY.fullmatch(currency) else None,
                       "currency": currency if CURRENCY.fullmatch(currency) else None})
    return result


def insider_rows(rows):
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            continue
        day = date_value(row.get("transactionDate"))
        shares = numeric(row.get("change"))
        if day and shares is not None:
            result.append({"name": row["name"][:140], "date": day, "change": shares,
                           "code": str(row.get("transactionCode") or "")[:8]})
    return sorted(result, key=lambda row: row["date"], reverse=True)[:12]


def filings_rows(rows):
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        day = date_value(str(row.get("filedDate") or "")[:10])
        form = row.get("form")
        try:
            url = urlsplit(row.get("filingUrl") or row.get("reportUrl") or "")
        except (TypeError, ValueError, AttributeError):
            continue
        if day and isinstance(form, str) and url.scheme == "https" and url.hostname in ("www.sec.gov", "sec.gov") and url.username is None:
            result[url.geturl()] = {"date": day, "form": form[:30], "url": url.geturl()}
    return sorted(result.values(), key=lambda row: row["date"], reverse=True)[:12]


def company_research(api_key, symbol, currency, previous):
    deadline = monotonic() + 24
    try:
        row = market.finnhub("stock/profile2", api_key, symbol=symbol)
    except market.MarketRestricted:
        return {"status": "restricted"}
    profile = market.normalize_company_profile(row, symbol, currency)
    if not profile:
        if previous.get("profile"):
            raise market.MarketUnavailable
        return {}
    profile.update({field: value for field in ("marketCapitalization", "shareOutstanding")
                    if (value := numeric(row.get(field))) is not None})
    data = {key: value for key, value in previous.items() if key != "status"}
    data["profile"] = profile
    coverage = {"prices": "missing"}

    def metrics():
        result = market.finnhub("stock/metric", api_key, symbol=symbol, metric="all").get("metric")
        if isinstance(result, dict):
            return {key: number for key, value in result.items() if (number := numeric(value)) is not None}
        return {}

    def quote_history():
        quote = market.market_quote(api_key, symbol)
        points = {point["date"]: point for point in previous.get("prices", [])}
        if quote:
            price, stamp, _ = quote
            traded = datetime.fromtimestamp(stamp, MARKET_ZONE)
            points[traded.date().isoformat()] = {"date": traded.date().isoformat(), "price": float(price),
                                                "quotedAt": traded.astimezone(timezone.utc).isoformat()}
        return sorted(points.values(), key=lambda point: point["date"])[-366:]

    def dataset(endpoint, collection, **params):
        rows = market.finnhub(endpoint, api_key, symbol=symbol, **params).get(collection)
        return rows if isinstance(rows, list) else []

    def targets():
        row = market.finnhub("stock/price-target", api_key, symbol=symbol)
        values = {key: value for key in ("targetLow", "targetHigh", "targetMean", "targetMedian", "numberAnalysts")
                  if (value := numeric(row.get(key))) is not None}
        if row.get("symbol") != symbol or not any(key.startswith("target") and value > 0 for key, value in values.items()):
            return None
        return {**values, "date": date_value(str(row.get("lastUpdated", ""))[:10])}

    def forecasts(endpoint, value):
        return [row for row in reversed(dated_rows(dataset(endpoint, "data", freq="annual"),
                (value + "Avg", value + "Low", value + "High", "numberAnalysts")))
                if row["date"] >= today.isoformat()][:4]

    def peers():
        rows = market.finnhub_rows("stock/peers", api_key, symbol=symbol)
        return list(dict.fromkeys(item for item in rows
                    if isinstance(item, str) and item != symbol and re.fullmatch(market.SYMBOL, item)))[:8]

    today = now().date()
    requests = [
        ("metrics", metrics),
        ("earnings", lambda: dated_rows(market.finnhub_rows("stock/earnings", api_key, symbol=symbol, limit=8),
                                        ("actual", "estimate", "surprise", "surprisePercent"))),
        ("recommendations", lambda: dated_rows(market.finnhub_rows("stock/recommendation", api_key, symbol=symbol),
                                                ("strongBuy", "buy", "hold", "sell", "strongSell"))),
        ("news", lambda: news_rows(market.finnhub_rows("company-news", api_key, symbol=symbol, **{
            "from": (today - timedelta(days=14)).isoformat(), "to": today.isoformat(),
        }))),
        ("reported", lambda: reported_rows(dataset("stock/financials-reported", "data", freq="annual",
                                                   **{"from": (today - timedelta(days=5 * 366)).isoformat()}))),
        ("targets", targets),
        ("ownership", lambda: ownership_rows(dataset("stock/ownership", "ownership", limit=8))),
        ("peers", peers),
        ("dividends", lambda: dated_rows(dataset("stock/dividend2", "data"), ("amount",), period="exDate", limit=24)),
        ("epsForecasts", lambda: forecasts("stock/eps-estimate", "eps")),
        ("revenueForecasts", lambda: forecasts("stock/revenue-estimate", "revenue")),
        ("executives", lambda: executive_rows(dataset("stock/executive", "executive"))),
        ("insiders", lambda: insider_rows(dataset("stock/insider-transactions", "data",
                      **{"from": (today - timedelta(days=120)).isoformat(), "to": today.isoformat()}))),
        ("filings", lambda: filings_rows(market.finnhub_rows("stock/filings", api_key, symbol=symbol,
                      **{"from": (today - timedelta(days=365)).isoformat(), "to": today.isoformat()}))),

    ]
    if currency == "USD":
        requests.insert(0, ("prices", quote_history))
    throttled = False
    for field, fetch in requests:
        if throttled or monotonic() >= deadline:
            coverage[field] = "temporary"
            continue
        try:
            data[field] = fetch()
        except market.MarketRestricted:
            data.pop(field, None)
            coverage[field] = "restricted"
        except market.MarketRateLimited:
            throttled = True
            coverage[field] = "temporary"
        except market.MarketUnavailable:
            coverage[field] = "temporary"
        else:
            coverage[field] = "available" if data[field] else "missing"
    return {**data, "coverage": coverage}
