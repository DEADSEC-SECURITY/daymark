"""Administrator access and Finnhub configuration."""

import json
import re
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from .db import InstanceSecret
from .market_credentials import FINNHUB_KEY, finnhub_key, save_finnhub_key
from .market_prices import MarketUnavailable, company_profile, market_quote
from .security import is_admin_session

API = "/api/admin"
TEST_SYMBOL = "AAPL"


def mount_admin(app, Database, ReadUser, WriteUser, settings):
    def require_admin(request, db, user):
        if not is_admin_session(request, db, user):
            raise HTTPException(403, "Sign in with a Daymark administrator account to continue.")

    def save_key(db, key):
        try:
            if market_quote(key, TEST_SYMBOL) is None:
                raise MarketUnavailable
        except MarketUnavailable:
            raise HTTPException(502, "Finnhub could not return a test quote. Check the key and try again.") from None
        save_finnhub_key(db, settings, key)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "The Finnhub configuration changed. Try again.") from None

    @app.get(API + "/settings")
    def admin_settings(request: Request, db: Database, user: ReadUser):
        require_admin(request, db, user)
        issuer = urlsplit(settings.oidc_issuer)
        source = "daymark" if db.get(InstanceSecret, FINNHUB_KEY) else "server" if settings.finnhub_api_key else None
        return {"finnhubSource": source, "authentikAdminUrl": f"{issuer.scheme}://{issuer.netloc}/if/admin/"}

    @app.put(API + "/finnhub", status_code=204)
    async def set_finnhub(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        encoded = bytearray()
        async for chunk in request.stream():
            if len(encoded) + len(chunk) > 1024:
                raise HTTPException(413, "The Finnhub key is too long.")
            encoded.extend(chunk)
        try:
            payload = json.loads(encoded)
        except ValueError:
            raise HTTPException(422, "Enter a valid Finnhub API key.") from None
        key = payload.get("apiKey") if isinstance(payload, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,160}", key.strip()):
            raise HTTPException(422, "Enter a valid Finnhub API key.")
        await run_in_threadpool(save_key, db, key.strip())

    @app.post(API + "/finnhub/test")
    def test_finnhub(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        key = finnhub_key(db, settings)
        if not key:
            raise HTTPException(409, "Save a Finnhub key before testing the connection.")
        try:
            quote = market_quote(key, TEST_SYMBOL)
        except MarketUnavailable:
            quote = None
        profile = company_profile(TEST_SYMBOL, "USD", key)
        return {
            "symbol": TEST_SYMBOL,
            "quote": {"price": str(quote[0]), "date": quote[2]} if quote else None,
            "companyName": profile["companyName"] if profile else None,
        }
