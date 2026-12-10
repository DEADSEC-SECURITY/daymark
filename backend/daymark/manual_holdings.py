"""Manual investment positions using the same valuation snapshots as connected portfolios."""

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import and_, select

from .coin_prices import (COIN_SLUG, CoinPricesUnavailable, coin_catalog, dealer_offers, find_coins,
                          fine_ounces, metal_quotes)
from .db import MANUAL_SOURCE, Account, BankItem, InvestmentSnapshot, Profile, User, now
from .fx import REFERENCE_CURRENCIES, CurrencyConversion, reference_rates
from .manual_accounts import apply_balance_change, opening_dates
from .market_credentials import finnhub_key
from .market_prices import SYMBOL, MarketUnavailable, current_quotes, market_quote, search_symbols, supports_market_pricing
from .security import lock_owned_profile, require_profile

MAX_HOLDINGS = 50
MAX_VALUE = Decimal("9999999999.99")


class CoinInput(BaseModel):
    catalog_slug: str | None = Field(default=None, pattern=f"^{COIN_SLUG}$")
    metal: Literal["gold", "silver"] | None = None
    weight: Decimal | None = Field(default=None, gt=0, le=1000, decimal_places=8)
    unit: Literal["g", "ozt"] | None = None
    purity: Decimal | None = Field(default=None, gt=0, le=100, decimal_places=6)

    @model_validator(mode="after")
    def validate_source(self):
        fields = (self.metal, self.weight, self.unit, self.purity)
        if self.catalog_slug and all(value is None for value in fields):
            return self
        if not self.catalog_slug and all(value is not None for value in fields):
            return self
        raise ValueError("Choose a catalog coin or enter its metal, weight, and purity.")


class HoldingInput(BaseModel):
    name: str = Field(default="", max_length=120)
    quantity: Decimal = Field(gt=0, le=1_000_000_000, decimal_places=8)
    cost_basis: Decimal | None = Field(default=None, ge=0, le=MAX_VALUE, decimal_places=2)
    unit_price: Decimal | None = Field(default=None, ge=0, le=1_000_000_000, decimal_places=8)
    unit_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    market_symbol: str | None = Field(default=None, pattern=f"^{SYMBOL}$")
    asset_type: Literal["equity", "commodity", "custom", "coin"] = "custom"
    coin: CoinInput | None = None

    @model_validator(mode="after")
    def validate_pricing(self):
        if self.asset_type == "coin" and self.coin:
            if (self.market_symbol is not None or self.unit_price is not None or self.unit_currency is not None
                    or (not self.coin.catalog_slug and not self.name.strip())):
                raise ValueError("Enter a coin name for custom specs. Coin pricing uses EUR metal value.")
        elif self.coin is not None or self.asset_type == "coin":
            raise ValueError("Specify a gold or silver coin.")
        elif self.market_symbol:
            if self.unit_price is not None or self.unit_currency is not None or self.asset_type == "custom":
                raise ValueError("Choose a listed security or commodity for market pricing.")
        elif self.unit_price is None or not self.name.strip():
            raise ValueError("Enter an asset name and a value per unit.")
        return self


def is_manual_investment(account):
    return account.kind == "investment" and account.provider_subtype != "non-custodial wallet"


def manual_account(db, profile_id, account_id):
    account = db.scalar(select(Account).join(BankItem, BankItem.id == Account.item_id).where(
        Account.id == account_id, Account.profile_id == profile_id, BankItem.environment == MANUAL_SOURCE,
    ))
    if account is None or not is_manual_investment(account):
        raise HTTPException(404, "Manual investment account not found.")
    return account


def minor_value(value):
    return int((Decimal(value) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def value_position(row, unit_price, valuation_date):
    market_value = minor_value(Decimal(row["quantity"]) * unit_price)
    if market_value > minor_value(MAX_VALUE):
        raise HTTPException(422, "This position exceeds the supported value.")
    value = Decimal(market_value) / 100
    return {**row, "quote": format(unit_price.normalize(), "f"), "marketValue": format(value, ".2f"),
            "unrealizedPnl": format(value - Decimal(row["costBasis"]), ".2f") if row["costBasis"] is not None else None,
            "valuationDate": valuation_date.isoformat()}


def manual_value(row, body, existing):
    source = body.unit_currency or row["currency"]
    if source != row["currency"] and source not in REFERENCE_CURRENCIES:
        raise HTTPException(422, "Choose a supported currency for the value per unit.")
    if existing and existing.get("pricing") == "manual":
        original = existing.get("originalValue")
        source_price = Decimal(original["amount"] if original else existing["quote"])
        source_code = original["currency"] if original else existing["currency"]
        if (source, body.unit_price) == (source_code, source_price):
            if original:
                row["originalValue"] = original
            return value_position(row, Decimal(existing["quote"]), date.fromisoformat(existing["valuationDate"]))

    recorded = now()
    result = CurrencyConversion(row["currency"], recorded.date()).value(body.unit_price, source, recorded.date())
    if result is None:
        raise HTTPException(502, "An ECB exchange rate is unavailable for this currency.")
    value, rate_date = result
    row["originalValue"] = {"amount": format(body.unit_price, "f"), "currency": source,
                            "recordedAt": recorded.isoformat(), "rateDate": rate_date.isoformat() if rate_date else None}
    return value_position(row, value, recorded.date())


def coin_details(coin, existing):
    if coin.catalog_slug:
        if existing.get("slug") == coin.catalog_slug:
            return {key: existing[key] for key in ("slug", "name", "metal", "fineOunces", "source")}
        try:
            match = coin_catalog().get(coin.catalog_slug)
        except CoinPricesUnavailable:
            raise HTTPException(502, "Coin lookup is unavailable. You can enter weight and purity instead.") from None
        if match is None:
            raise HTTPException(422, "Choose a coin from the catalog or enter its weight and purity.")
        return {**match, "source": "bullion-price-check"}
    return {"metal": coin.metal, "weight": str(coin.weight), "unit": coin.unit, "purity": str(coin.purity),
            "fineOunces": str(fine_ounces(coin.weight, coin.unit, coin.purity))}


def value_coin(row, quote):
    spot, observed = quote
    valued = {**row, "coin": {**row["coin"], "spotEur": str(spot), "spotAsOf": observed.isoformat()}}
    return value_position(valued, Decimal(row["coin"]["fineOunces"]) * spot, observed.date())


def coin_quote(quotes, row):
    quote = quotes.get(row["coin"]["metal"])
    recorded = row["coin"].get("spotAsOf")
    return quote if quote and (not recorded or quote[1].isoformat() >= recorded) else None


def with_account_value(row, conversion):
    if row["currency"] == conversion.currency:
        return row
    value = conversion.minor(minor_value(row["marketValue"]), row["currency"], date.fromisoformat(row["valuationDate"]))
    if value is None:
        raise HTTPException(502, "An ECB exchange rate is unavailable for this holding.")
    return {**row, "accountValue": {**value, "rateDate": value["rateDate"].isoformat()}}


def holdings_value(holdings):
    return sum(row["accountValue"]["amount"] if "accountValue" in row else minor_value(row["marketValue"])
               for row in holdings)


def position_totals(account, holdings):
    value = holdings_value(holdings)
    return {"currency": account.currency, "cashBalance": account.balance - value,
            "holdingsValue": value, "holdings": holdings}


def save_positions(db, account, snapshot, holdings):
    existing = snapshot.holdings if snapshot and snapshot.holdings is not None else []
    if holdings == existing:
        return
    delta = holdings_value(holdings) - holdings_value(existing)
    opening = opening_dates(db, account.profile_id, [account.id])[account.id]
    day = max(now().date(), opening)
    if delta:
        apply_balance_change(db, account, day, delta)
    if snapshot is None:
        snapshot = InvestmentSnapshot(profile_id=account.profile_id, account_id=account.id)
        db.add(snapshot)
    snapshot.holdings, snapshot.holdings_date = holdings, day


def holding_rows(db, account):
    snapshot = db.get(InvestmentSnapshot, (account.profile_id, account.id))
    return snapshot, list(snapshot.holdings or []) if snapshot else []


def account_quotes(quotes, currency):
    if currency == "USD":
        return {symbol: (*quote, None) for symbol, quote in quotes.items()}
    if currency != "EUR" or not quotes:
        return {}
    rates = reference_rates(now().date())
    result = {}
    for symbol, (price, timestamp, quote_date) in quotes.items():
        reference = rates.reference(quote_date, {"USD"})
        if reference:
            rate_date, units = reference
            euros = (price / units["USD"]).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
            result[symbol] = (euros, timestamp, quote_date, rate_date.isoformat())
    return result


def value_market_quote(row, quote):
    price, timestamp, quote_date, rate_date = quote
    valuation = {**row, "marketTimestamp": timestamp}
    if rate_date is not None:
        valuation["fxRateDate"] = rate_date
    return value_position(valuation, price, quote_date)


def fresh_quote(row, quote):
    return quote[1] >= row["marketTimestamp"] and (quote[3] or "") >= row.get("fxRateDate", "")


def update_quotes(db, account, quotes, spots):
    snapshot, holdings = holding_rows(db, account)
    by_currency = {currency: account_quotes(quotes, currency)
                   for currency in {row["currency"] for row in holdings if can_refresh_quote(row)}}
    conversion = CurrencyConversion(account.currency, now().date())
    updated = []
    available = set()
    for row in holdings:
        if row.get("pricing") == "metal":
            quote = coin_quote(spots, row)
            if quote:
                try:
                    row = with_account_value(value_coin(row, quote), conversion)
                    available.add(row["id"])
                except HTTPException:
                    # Keep the previous coin value if its conversion or new value is unavailable.
                    pass
            updated.append(row)
            continue
        quote = by_currency[row["currency"]].get(row["symbol"]) if can_refresh_quote(row) else None
        if quote:
            available.add(row["id"])
        updated.append(with_account_value(value_market_quote(row, quote), conversion)
                       if quote and fresh_quote(row, quote) else row)
    save_positions(db, account, snapshot, updated)
    return updated, available


def can_refresh_quote(row):
    return (row.get("pricing") == "market" and supports_market_pricing(row.get("assetType"), row["currency"])
            and row.get("marketUnit", row["currency"]) == "USD")


def account_market_symbols(holdings):
    return {row["symbol"] for row in holdings if can_refresh_quote(row)}


def account_metals(holdings):
    return {row["coin"]["metal"] for row in holdings if row.get("pricing") == "metal"}


def refresh_scheduled_quotes(factory, api_key):
    with factory() as db:
        entries = list(db.execute(select(InvestmentSnapshot, Profile.owner_id)
            .join(Account, and_(Account.profile_id == InvestmentSnapshot.profile_id, Account.id == InvestmentSnapshot.account_id))
            .join(BankItem, BankItem.id == Account.item_id).join(Profile, Profile.id == Account.profile_id)
            .where(BankItem.environment == MANUAL_SOURCE, Account.kind == "investment")))
        accounts = [(row.profile_id, row.account_id, owner, account_market_symbols(row.holdings or []),
                     account_metals(row.holdings or []))
                    for row, owner in entries]
    symbols = set().union(*(ids for _, _, _, ids, _ in accounts))
    quotes = current_quotes(api_key, symbols) if api_key else {}
    spots = metal_quotes(set().union(*(metals for _, _, _, _, metals in accounts)))
    for profile_id, account_id, owner, symbols, metals in accounts:
        if not (symbols.intersection(quotes) or metals.intersection(spots)):
            continue
        try:
            with factory.begin() as db:
                user = db.get(User, owner)
                if user is None:
                    continue
                lock_owned_profile(db, user, profile_id)
                update_quotes(db, manual_account(db, profile_id, account_id), quotes, spots)
        except HTTPException:
            # A deleted account or an out-of-range valuation must not stop updates for other accounts.
            continue


def mount_manual_holdings(app, Database, ReadUser, WriteUser, settings):
    path = "/api/profiles/{profile_id}/accounts/{account_id}/manual-holdings"

    @app.get(path)
    def holdings(profile_id: str, account_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        account = manual_account(db, profile_id, account_id)
        _, rows = holding_rows(db, account)
        return {**position_totals(account, rows), "marketConfigured": bool(finnhub_key(db, settings))}

    @app.get(path + "/search")
    def search(profile_id: str, account_id: str, db: Database, user: ReadUser,
               query: str = Query(min_length=1, max_length=80), kind: Literal["equity", "commodity"] = "equity"):
        require_profile(db, user, profile_id, owner=True)
        account = manual_account(db, profile_id, account_id)
        api_key = finnhub_key(db, settings)
        if not api_key:
            raise HTTPException(503, "Market lookup requires a Finnhub key. You can enter a value manually.")
        if not query.strip():
            return []
        try:
            return search_symbols(api_key, query.strip(), kind, account.currency)
        except MarketUnavailable:
            raise HTTPException(502, "Market lookup is temporarily unavailable.") from None

    @app.get(path + "/coins")
    def coins(profile_id: str, account_id: str, db: Database, user: ReadUser,
              query: str = Query(min_length=1, max_length=80)):
        require_profile(db, user, profile_id, owner=True)
        manual_account(db, profile_id, account_id)
        try:
            return find_coins(query)
        except CoinPricesUnavailable:
            raise HTTPException(502, "Coin lookup is temporarily unavailable. Enter weight and purity instead.") from None

    @app.get(path + "/{holding_id}/dealer-offers")
    def offers(profile_id: str, account_id: str, holding_id: UUID, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        account = manual_account(db, profile_id, account_id)
        _, rows = holding_rows(db, account)
        slug = next((row.get("coin", {}).get("slug") for row in rows if row["id"] == str(holding_id)), None)
        if not slug:
            raise HTTPException(404, "No catalog coin is linked to this holding.")
        try:
            return dealer_offers(slug)
        except CoinPricesUnavailable:
            raise HTTPException(502, "Dealer offers are temporarily unavailable.") from None

    @app.put(path + "/{holding_id}")
    def save(profile_id: str, account_id: str, holding_id: UUID, body: HoldingInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True)
        account = manual_account(db, profile_id, account_id)
        identity = str(holding_id)
        row = {"id": identity, "quantity": format(body.quantity.normalize(), "f"), "currency": account.currency,
               "costBasis": format(body.cost_basis, ".2f") if body.cost_basis is not None else None,
               "assetType": body.asset_type}
        if body.coin:
            _, previous = holding_rows(db, account)
            saved_coin = next((record.get("coin", {}) for record in previous if record["id"] == identity), {})
            details = coin_details(body.coin, saved_coin)
            name = details.get("name") or body.name.strip()
            row.update(symbol=name, description=name, pricing="metal", coin=details)
            spot = metal_quotes({details["metal"]}).get(details["metal"])
        elif body.market_symbol:
            api_key = finnhub_key(db, settings)
            if not api_key:
                raise HTTPException(503, "Market pricing requires a Finnhub key.")
            if not supports_market_pricing(body.asset_type, account.currency):
                raise HTTPException(422, "Use a manual value for assets outside U.S. stock and ETF coverage or USD and EUR accounts.")
            try:
                match = next((entry for entry in search_symbols(api_key, body.market_symbol, body.asset_type, account.currency)
                              if entry["symbol"] == body.market_symbol), None)
                if not match:
                    raise HTTPException(422, "Choose a supported U.S.-listed asset.")
                quote = market_quote(api_key, body.market_symbol)
            except MarketUnavailable:
                quote = None
            if quote is None:
                raise HTTPException(502, "No market quote is available for this asset.")
            row.update(symbol=match["symbol"], description=match["name"], pricing="market", marketUnit=match["unit"])
        else:
            name = body.name.strip()
            row.update(symbol=name, description=name, pricing="manual")
        lock_owned_profile(db, user, profile_id)
        db.refresh(account)
        snapshot, rows = holding_rows(db, account)
        other_rows = [existing for existing in rows if existing["id"] != identity]
        if len(other_rows) >= MAX_HOLDINGS:
            raise HTTPException(409, "This account already has 50 holdings.")
        if body.market_symbol and any(
            other.get("pricing") == "market" and other["symbol"] == row["symbol"] for other in other_rows
        ):
            raise HTTPException(409, "That ticker is already in this account. Edit its existing position.")
        existing = next((previous for previous in rows if previous["id"] == identity), None)
        row["currency"] = "EUR" if body.coin else existing["currency"] if existing else account.currency
        if body.coin:
            previous_coin = existing.get("coin", {}) if existing else {}
            if previous_coin.get("metal") == details["metal"] and previous_coin.get("spotAsOf"):
                recorded = datetime.fromisoformat(previous_coin["spotAsOf"])
                if spot is None or spot[1] < recorded:
                    spot = (Decimal(previous_coin["spotEur"]), recorded)
            if spot is None:
                raise HTTPException(502, "The EUR metal price is temporarily unavailable. Try again later.")
            priced = value_coin(row, spot)
        elif body.market_symbol:
            quote = account_quotes({body.market_symbol: quote}, row["currency"]).get(body.market_symbol)
            if quote is None:
                raise HTTPException(502, "An ECB exchange rate is unavailable for this market quote.")
            if (existing and row["symbol"] == existing["symbol"] and can_refresh_quote(existing)
                    and not fresh_quote(existing, quote)):
                quote = (Decimal(existing["quote"]), existing["marketTimestamp"],
                         date.fromisoformat(existing["valuationDate"]), existing.get("fxRateDate"))
            priced = value_market_quote(row, quote)
        else:
            priced = manual_value(row, body, existing)
        priced = with_account_value(priced, CurrencyConversion(account.currency, now().date()))
        save_positions(db, account, snapshot, sorted([*other_rows, priced], key=lambda holding: (holding["symbol"], holding["id"])))
        db.commit()
        return priced

    @app.delete(path + "/{holding_id}", status_code=204)
    def remove(profile_id: str, account_id: str, holding_id: UUID, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        account = manual_account(db, profile_id, account_id)
        snapshot, rows = holding_rows(db, account)
        save_positions(db, account, snapshot, [row for row in rows if row["id"] != str(holding_id)])
        db.commit()

    @app.post(path + "/refresh")
    def refresh(profile_id: str, account_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True)
        account = manual_account(db, profile_id, account_id)
        api_key = finnhub_key(db, settings)
        _, rows = holding_rows(db, account)
        symbols = account_market_symbols(rows)
        metals = account_metals(rows)
        if not api_key and not metals:
            raise HTTPException(503, "Stock market pricing requires a Finnhub key.")
        quotes = current_quotes(api_key, symbols) if api_key else {}
        spots = metal_quotes(metals)
        lock_owned_profile(db, user, profile_id)
        db.refresh(account)
        db.expire_all()
        updated, available = update_quotes(db, account, quotes, spots)
        if (symbols or metals) and not available:
            raise HTTPException(502, "Market quotes or exchange rates are temporarily unavailable. Previous values were kept.")
        db.commit()
        unavailable = {row["symbol"] for row in updated if row.get("pricing") in {"market", "metal"}
                       and row["id"] not in available}
        return {**position_totals(account, updated), "unavailable": sorted(unavailable)}
