"""Read-only prices and estimates for manually tracked assets."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.client import HTTPException as TransportError, HTTPSConnection
import json
import re
from threading import Lock
from time import monotonic, sleep
from typing import Literal
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator

from .coin_prices import positive_decimal
from .db import now

AssetKind = Literal["trading_card", "watch", "crypto", "motorcycle", "rv", "real_estate"]
ASSET_PROVIDERS = {
    "trading_card": "pricecharting", "watch": "watchcharts", "crypto": "coingecko",
    "motorcycle": "marketcheck", "rv": "marketcheck", "real_estate": "rentcast",
}
ASSET_KEY_FIELDS = {provider: f"{provider}_api_key" for provider in set(ASSET_PROVIDERS.values())}
CARD_GRADES = {"raw": "loose-price", "grade8": "new-price", "grade9": "graded-price",
               "psa10": "manual-only-price"}
watch_lock = Lock()
watch_next_request = 0.0


class AssetDetails(BaseModel):
    kind: AssetKind
    reference: str = Field(default="", max_length=100)
    brand: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=100)
    year: int | None = Field(default=None, ge=1900, le=2100)
    mileage: int | None = Field(default=None, ge=0, le=2_000_000)
    country: str = Field(default="", pattern=r"^(?:[A-Z]{2})?$")
    address: str = Field(default="", max_length=240)
    notes: str = Field(default="", max_length=240)
    grade: Literal["raw", "grade8", "grade9", "psa10"] = "raw"
    auto_price: bool = False

    @model_validator(mode="after")
    def validate_auto_price(self):
        if self.auto_price and (self.kind != "crypto" or not self.reference.strip()):
            raise ValueError("Automatic pricing requires a CoinGecko asset ID.")
        return self


class AssetPriceUnavailable(Exception):
    pass


def fetch_prices(url, params, headers=None):
    endpoint = urlsplit(url)
    connection = HTTPSConnection(endpoint.hostname, timeout=7)
    try:
        # This request path can contain credentials or a property address. Keep it out of logs.
        connection.request("GET", endpoint.path + "?" + urlencode(params),
                           headers={"Accept": "application/json", **(headers or {})})
        response = connection.getresponse()
        if response.status != 200:
            raise AssetPriceUnavailable
        payload = response.read(1_048_577)
        if len(payload) > 1_048_576:
            raise AssetPriceUnavailable
        return json.loads(payload, parse_float=Decimal)
    except (OSError, TransportError, ValueError):
        raise AssetPriceUnavailable from None
    finally:
        connection.close()


def price_value(value):
    return positive_decimal(value, 1_000_000_000)


def result(source, price, currency, label, *, as_of=None, low=None, high=None, count=None, match=None):
    price = price_value(price)
    if price is None:
        raise AssetPriceUnavailable
    low, high = price_value(low), price_value(high)
    return {"source": source, "amount": str(price), "currency": currency, "label": label,
            "asOf": (as_of or now().date()).isoformat(),
            "low": str(low) if low is not None else None, "high": str(high) if high is not None else None,
            "count": count, "match": match}


def crypto_prices(key, references):
    if not key or not references:
        return {}
    quotes = {}
    ids = sorted(ref for ref in references if re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", ref))
    for start in range(0, len(ids), 75):
        batch = ids[start:start + 75]
        try:
            data = fetch_prices("https://api.coingecko.com/api/v3/simple/price",
                                {"ids": ",".join(batch), "vs_currencies": "eur", "include_last_updated_at": "true"},
                                {"x-cg-demo-api-key": key})
        except AssetPriceUnavailable:
            continue
        for ref in batch:
            row = data.get(ref) if isinstance(data, dict) else None
            if not isinstance(row, dict) or type(row.get("last_updated_at")) is not int:
                continue
            price = price_value(row.get("eur"))
            try:
                stamp = datetime.fromtimestamp(row["last_updated_at"], timezone.utc)
            except (ValueError, OverflowError, OSError):
                continue
            if price is not None and now() - timedelta(hours=24) <= stamp <= now() + timedelta(minutes=5):
                quotes[ref] = price, stamp
    return quotes


def card_price(key, asset):
    ref = asset.reference.strip()
    if not ref.isascii() or not ref.isdecimal():
        raise HTTPException(422, "Enter the numeric PriceCharting product ID.")
    data = fetch_prices("https://www.pricecharting.com/api/product", {"t": key, "id": ref})
    if not isinstance(data, dict) or data.get("status") != "success":
        raise AssetPriceUnavailable
    category = str(data.get("console-name", "")).lower()
    genre = str(data.get("genre", "")).lower()
    if "card" not in genre and not category.startswith(("pokemon", "magic", "yugioh", "lorcana", "one piece",
                                                        "baseball", "basketball", "football", "hockey", "soccer")):
        raise HTTPException(422, "This PriceCharting ID could not be verified as a trading card.")
    cents = price_value(data.get(CARD_GRADES[asset.grade]))
    return result("PriceCharting", cents / 100 if cents else None, "USD", "Price guide estimate",
                  match=str(data.get("product-name", ""))[:160])


def watch_request(endpoint, key, params):
    global watch_next_request
    with watch_lock:
        if pause := max(0, watch_next_request - monotonic()):
            sleep(pause)
        watch_next_request = monotonic() + 1.05
        return fetch_prices(f"https://api.watchcharts.com/v3/{endpoint}", params, {"x-api-key": key})


def watch_price(key, asset):
    try:
        reference = str(UUID(asset.reference.strip()))
    except ValueError:
        if not asset.brand.strip() or not asset.reference.strip():
            raise HTTPException(422, "Enter the watch brand and exact reference number.") from None
        data = watch_request("search/watch", key, {
            "brand_name": asset.brand.strip(), "reference": asset.reference.strip(), "exact_match": "true",
        })
        matches = data if isinstance(data, list) else data.get("results", []) if isinstance(data, dict) else []
        if not isinstance(matches, list) or not matches:
            raise AssetPriceUnavailable from None
        if len(matches) != 1:
            raise HTTPException(422, "Several watches match that reference. Enter the exact WatchCharts UUID.") from None
        if not isinstance(matches[0], dict):
            raise AssetPriceUnavailable from None
        try:
            reference = str(UUID(str(matches[0].get("uuid"))))
        except ValueError:
            raise AssetPriceUnavailable from None
    data = watch_request("watch/info", key, {"uuid": reference, "currency": "EUR"})
    if not isinstance(data, dict):
        raise AssetPriceUnavailable
    try:
        as_of = date.fromisoformat(data.get("updated", ""))
    except (TypeError, ValueError):
        raise AssetPriceUnavailable from None
    return result("WatchCharts", data.get("market_price"), "EUR", "Used, with box and papers",
                  as_of=as_of, match=str(data.get("name", ""))[:160])


def vehicle_prices(key, asset):
    if asset.country != "US" or not asset.brand.strip() or not asset.model.strip() or asset.year is None:
        raise HTTPException(422, "Enter the U.S. vehicle’s make, model, and year.")
    segment = "rv" if asset.kind == "rv" else "motorcycle"
    params = {"api_key": key, "make": asset.brand.strip(), "model": asset.model.strip(), "year": asset.year,
              "rows": 0, "stats": "price"}
    if asset.mileage is not None:
        params["miles_range"] = f"{max(0, asset.mileage - 10000)}-{asset.mileage + 10000}"
    data = fetch_prices(f"https://api.marketcheck.com/v2/search/{segment}/active", params)
    stats = data.get("stats") if isinstance(data, dict) else None
    prices = stats.get("price") if isinstance(stats, dict) else None
    if not isinstance(prices, dict) or type(prices.get("count")) is not int or prices["count"] < 1:
        raise AssetPriceUnavailable
    return result("MarketCheck", prices.get("median"), "USD", "Median dealer asking price",
                  low=prices.get("min"), high=prices.get("max"), count=prices["count"])


def property_price(key, asset):
    if asset.country != "US" or not asset.address.strip():
        raise HTTPException(422, "Enter a complete U.S. property address to request an estimate.")
    data = fetch_prices("https://api.rentcast.io/v1/avm/value", {"address": asset.address.strip()}, {"X-Api-Key": key})
    if not isinstance(data, dict):
        raise AssetPriceUnavailable
    comps = data.get("comparables")
    return result("RentCast", data.get("price"), "USD", "Automated home value estimate",
                  low=data.get("priceRangeLow"), high=data.get("priceRangeHigh"),
                  count=len(comps) if isinstance(comps, list) else None)


def asset_price(key, asset):
    if asset.kind == "crypto":
        ref = asset.reference.strip().lower()
        quote = crypto_prices(key, {ref}).get(ref)
        if quote is None:
            raise AssetPriceUnavailable
        return result("CoinGecko", quote[0], "EUR", "Market quote", as_of=quote[1].date())
    lookup = {"trading_card": card_price, "watch": watch_price, "motorcycle": vehicle_prices,
              "rv": vehicle_prices, "real_estate": property_price}[asset.kind]
    return lookup(key, asset)
