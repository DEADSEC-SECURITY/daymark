"""Public instrument lookup and quotes. Requests contain tickers or search text only."""

import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode

SYMBOL = r"[A-Z0-9][A-Z0-9.\-]{0,23}"


class MarketUnavailable(Exception):
    pass


def fmp_rows(endpoint, api_key, **query):
    client = HTTPSConnection("financialmodelingprep.com", timeout=5)
    try:
        client.request("GET", "/stable/" + endpoint + "?" + urlencode({**query, "apikey": api_key}),
                       headers={"Accept": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise MarketUnavailable
        payload = json.loads(response.read(2 * 1024 * 1024), parse_float=Decimal)
    except (HTTPException, OSError, ValueError):
        raise MarketUnavailable from None
    finally:
        client.close()
    if not isinstance(payload, list):
        raise MarketUnavailable
    return [row for row in payload if isinstance(row, dict)]


def search_symbols(api_key, query, kind, currency):
    if kind == "commodity":
        rows = fmp_rows("commodities-list", api_key)
        term = query.casefold()
        rows = [row for row in rows if any(term in str(row.get(field) or "").casefold() for field in ("symbol", "name"))]
    else:
        rows = fmp_rows("search-symbol", api_key, query=query, limit=20)
        if not any(row.get("symbol") == query.upper() for row in rows):
            rows += fmp_rows("search-name", api_key, query=query, limit=20)
    matches = {}
    for row in rows:
        symbol, name, unit = row.get("symbol"), row.get("name"), row.get("currency")
        if not isinstance(symbol, str) or not re.fullmatch(SYMBOL, symbol) or not isinstance(name, str):
            continue
        code = "GBP" if unit in ("GBp", "GBX") else unit
        if code != currency:
            continue
        matches.setdefault(symbol, {"symbol": symbol, "name": name[:120], "currency": code,
                                    "unit": unit, "kind": kind, "exchange": str(row.get("exchange") or "")[:24]})
    return list(matches.values())[:20]


def quote_from_rows(rows, symbol):
    for row in rows:
        if row.get("symbol") != symbol:
            continue
        try:
            price = Decimal(str(row["price"]))
            stamp = int(row["timestamp"])
            day = datetime.fromtimestamp(stamp, timezone.utc).date()
        except (InvalidOperation, OverflowError, OSError, ValueError, TypeError, KeyError):
            continue
        if price.is_finite() and 0 < price <= 1_000_000_000 and stamp > 0:
            return price, stamp, day
    return None


def market_quote(api_key, symbol):
    return quote_from_rows(fmp_rows("quote", api_key, symbol=symbol), symbol)


def current_quotes(api_key, symbols):
    if not symbols:
        return {}
    quotes = {}
    for symbol in sorted(symbols):
        try:
            quote = market_quote(api_key, symbol)
        except MarketUnavailable:
            # A rejected symbol must not hide quotes that were available for other positions.
            continue
        if quote:
            quotes[symbol] = quote
    return quotes
