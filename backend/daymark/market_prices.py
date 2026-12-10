"""Finnhub lookup and pricing for public instruments."""

import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode, urlsplit

SYMBOL = r"[A-Z0-9][A-Z0-9.\-]{0,23}"
STOCK_TYPES = {"common stock", "preferred stock", "adr", "etf", "etp", "reit", "closed-end fund"}


class MarketUnavailable(Exception):
    pass


class MarketRateLimited(MarketUnavailable):
    pass


class MarketRestricted(MarketUnavailable):
    pass


def finnhub(endpoint, api_key, **query):
    return _finnhub(endpoint, api_key, dict, query)


def finnhub_rows(endpoint, api_key, **query):
    return _finnhub(endpoint, api_key, list, query)


def _finnhub(endpoint, api_key, response_type, query):
    client = HTTPSConnection("finnhub.io", timeout=5)
    try:
        client.request("GET", "/api/v1/" + endpoint + "?" + urlencode(query),
                       headers={"Accept": "application/json", "X-Finnhub-Token": api_key})
        response = client.getresponse()
        if response.status == 429:
            raise MarketRateLimited
        if response.status == 403:
            raise MarketRestricted
        if response.status != 200:
            raise MarketUnavailable
        payload = json.loads(response.read(2 * 1024 * 1024), parse_float=Decimal)
    except (HTTPException, OSError, ValueError):
        raise MarketUnavailable from None
    finally:
        client.close()
    if not isinstance(payload, response_type) or (isinstance(payload, dict) and "error" in payload):
        raise MarketUnavailable
    return payload


def supports_market_pricing(kind, currency):
    return kind == "equity" and currency in ("USD", "EUR")


def search_symbols(api_key, query, kind, currency):
    if not supports_market_pricing(kind, currency):
        return []
    rows = finnhub("search", api_key, q=query, exchange="US").get("result")
    if not isinstance(rows, list):
        raise MarketUnavailable
    matches = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol, name = row.get("symbol"), row.get("description")
        if (not isinstance(symbol, str) or not re.fullmatch(SYMBOL, symbol)
                or not isinstance(name, str) or not name.strip()
                or str(row.get("type") or "").casefold() not in STOCK_TYPES):
            continue
        matches.setdefault(symbol, {"symbol": symbol, "name": name[:120], "currency": "USD",
                                    "unit": "USD", "kind": kind, "exchange": "US"})
    return sorted(matches.values(), key=lambda row: row["symbol"] != query.upper())[:20]


def market_quote(api_key, symbol):
    row = finnhub("quote", api_key, symbol=symbol)
    try:
        price = Decimal(str(row["c"]))
        stamp = row["t"]
        if type(stamp) is not int or stamp <= 0:
            return None
        day = datetime.fromtimestamp(stamp, timezone.utc).date()
    except (InvalidOperation, OverflowError, OSError, ValueError, TypeError, KeyError):
        return None
    if price.is_finite() and 0 < price <= 1_000_000_000:
        return price, stamp, day
    return None


def current_quotes(api_key, symbols):
    quotes = {}
    for symbol in sorted(symbols):
        try:
            quote = market_quote(api_key, symbol)
        except MarketRateLimited:
            break
        except MarketUnavailable:
            # A rejected symbol must not hide quotes available for other positions.
            continue
        if quote:
            quotes[symbol] = quote
    return quotes


def company_profile(symbol, currency, api_key):
    try:
        row = finnhub("stock/profile2", api_key, symbol=symbol)
    except MarketUnavailable:
        return None
    return normalize_company_profile(row, symbol, currency)


def normalize_company_profile(row, symbol, currency):
    if row.get("ticker") != symbol or row.get("currency") != currency:
        return None
    fields = {"companyName": "name", "industry": "finnhubIndustry", "exchangeFullName": "exchange", "country": "country"}
    result = {key: row[source].strip()[:180] for key, source in fields.items()
              if isinstance(row.get(source), str) and row[source].strip()}
    if not result.get("companyName"):
        return None
    try:
        result["ipoDate"] = date.fromisoformat(row.get("ipo")).isoformat()
    except (TypeError, ValueError):
        pass
    try:
        website = urlsplit(row.get("weburl") or "")
        if website.scheme == "https" and website.hostname and website.username is None:
            result["website"] = website.geturl()
    except (ValueError, TypeError, AttributeError):
        pass
    return result
