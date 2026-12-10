"""Coin specifications, Bullion Price Check dealer offers, and Gold API EUR spot."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import re
from time import monotonic

import httpx

from .db import now

BULLION_URL = "https://bullionpricecheck.com"
GOLD_API_URL = "https://api.gold-api.com"
COIN_SLUG = r"[a-z0-9][a-z0-9-]{0,99}"
SYMBOLS = {"gold": "XAU", "silver": "XAG"}
GRAMS_PER_TROY_OUNCE = Decimal("31.1034768")
HEADERS = {"User-Agent": "Daymark/0.1 (+https://github.com/DEADSEC-SECURITY/daymark)"}


class CoinPricesUnavailable(Exception):
    pass


def provider_json(url, **params):
    try:
        with httpx.Client(timeout=6, trust_env=False, headers=HEADERS) as client:
            response = client.get(url, params=params)
            response.raise_for_status()
            data = response.json(parse_float=Decimal)
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (httpx.HTTPError, ValueError):
        raise CoinPricesUnavailable from None


def positive_decimal(value, maximum):
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and 0 < amount <= maximum:
            return amount
    except InvalidOperation:
        pass
    return None


def timestamp(value):
    try:
        result = datetime.fromisoformat(value)
        if result.tzinfo is not None:
            return result.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


@lru_cache(maxsize=2)
def cached_catalog(bucket):
    data = provider_json(BULLION_URL + "/api/v1/catalog", type="products")
    rows = data.get("products")
    if not isinstance(rows, list):
        raise CoinPricesUnavailable
    catalog = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        slug, name, metal = (row.get(field) for field in ("slug", "name", "metal"))
        fine_weight = positive_decimal(row.get("troy_oz"), 1000)
        if (not isinstance(slug, str) or not re.fullmatch(COIN_SLUG, slug) or not isinstance(name, str)
                or metal not in ("gold", "silver") or fine_weight is None):
            continue
        # The catalog also includes bars, rounds and mixed products sold by face value.
        if re.search(r'\b(?:bars?|rounds?|face|shot|grain)\b', name, re.IGNORECASE):
            continue
        catalog[slug] = {"slug": slug, "name": name[:120], "metal": metal, "fineOunces": str(fine_weight)}
    return catalog


def coin_catalog():
    return cached_catalog(int(monotonic() // 3600))


def coin_spec(slug):
    if slug in ROYAL_MINT_COINS:
        return ROYAL_MINT_COINS[slug]
    match = coin_catalog().get(slug)
    return {**match, "source": "bullion-price-check"} if match else None


def find_coins(query):
    query = re.sub(r"\bgeorge (?:the )?(?:5|five|fifth)\b", "george v", query.casefold())
    query = re.sub(r"£\s*1\b", "one pound", query)
    terms = [term for term in re.findall(r"[a-z0-9]+", query) if term not in {"coin", "coins"}]
    if not terms:
        return []

    def matches(coin, aliases=""):
        name = f'{coin["name"]} {coin["metal"]} {aliases}'.casefold()
        words = re.findall(r"[a-z0-9]+", name)
        return all(term in words if len(term) == 1 else term in name for term in terms)

    presets = [coin for slug, coin in ROYAL_MINT_COINS.items() if matches(coin, ROYAL_MINT_ALIASES[slug])]
    try:
        dealer_catalog = coin_catalog()
    except CoinPricesUnavailable:
        if presets:
            return presets
        raise
    dealer_matches = [coin for slug, coin in dealer_catalog.items() if slug not in ROYAL_MINT_COINS and matches(coin)]
    return (presets + dealer_matches)[:15]


def fine_ounces(weight, unit, purity):
    ounces = weight / GRAMS_PER_TROY_OUNCE if unit == "g" else weight
    return ounces * purity / 100


# Standard weights and 22-carat alloy from the Coinage Act 1870.
ROYAL_MINT_COINS = {
    slug: {"slug": slug, "name": name, "metal": "gold", "source": "royal-mint",
           "sourceUrl": source, "fineOunces": str(fine_ounces(Decimal(grams), "g", Decimal(22) / 24 * 100))}
    for slug, name, grams, source in (
        ("daymark-george-v-full-sovereign", "George V Full Sovereign", "7.98805",
         "https://www.royalmint.com/shop/coin-sets/The-George-V-First-and-Last-Sovereign-Set/"),
        ("daymark-george-v-half-sovereign", "George V Half-Sovereign", "3.99402",
         "https://www.royalmint.com/sovereign/all/George-V-Half-Sovereign/"),
    )
}
ROYAL_MINT_ALIASES = {
    "daymark-george-v-full-sovereign": "united kingdom uk british great britain one pound 1 pound 20 shillings",
    "daymark-george-v-half-sovereign": "united kingdom uk british great britain half pound 10 shillings",
}


@lru_cache(maxsize=8)
def cached_spot(metal, bucket):
    symbol = SYMBOLS[metal]
    data = provider_json(f"{GOLD_API_URL}/price/{symbol}/EUR")
    price = positive_decimal(data.get("price"), 1_000_000)
    checked = timestamp(data.get("updatedAt"))
    today = now()
    if (data.get("symbol") != symbol or data.get("currency") != "EUR" or price is None or checked is None
            or not today - timedelta(days=3) <= checked <= today + timedelta(minutes=5)):
        raise CoinPricesUnavailable
    return price, checked


def metal_quotes(metals):
    bucket = int(monotonic() // 300)
    quotes = {}
    for metal in metals:
        try:
            quotes[metal] = cached_spot(metal, bucket)
        except CoinPricesUnavailable:
            continue
    return quotes


@lru_cache(maxsize=100)
def cached_dealer_offers(slug, bucket):
    data = provider_json(BULLION_URL + "/api/v1/prices/" + slug)
    product, freshness, dealers = (data.get(field) for field in ("product", "freshness", "dealers"))
    if (not isinstance(product, dict) or product.get("slug") != slug
            or not isinstance(freshness, dict) or not isinstance(dealers, list)):
        raise CoinPricesUnavailable
    offers = []
    if freshness.get("prices_stale") is False:
        for row in dealers:
            if not isinstance(row, dict):
                continue
            dealer = row.get("dealer")
            price = positive_decimal(row.get("price_usd"), 100_000_000)
            checked = timestamp(row.get("checked"))
            if isinstance(dealer, str) and dealer.strip() and price is not None and checked is not None:
                offers.append({"dealer": dealer[:120], "price": format(price, ".2f"),
                               "checkedAt": checked.isoformat()})
    return {"offers": offers[:8], "currency": "USD",
            "sourceUrl": f"{BULLION_URL}/cheapest/{slug}"}


def dealer_offers(slug):
    if not re.fullmatch(COIN_SLUG, slug):
        raise CoinPricesUnavailable
    return cached_dealer_offers(slug, int(monotonic() // 60))
