"""Administrator access, Finnhub configuration, and outgoing email configuration."""

import json
import re
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from .db import InstanceSecret
from .email_delivery import (
    SMTP_CONFIG, EmailUnavailable, SmtpConfig, email_sender, email_transport, save_smtp, saved_smtp, verify_smtp,
)
from .market_credentials import FINNHUB_KEY, finnhub_key, save_finnhub_key
from .market_prices import MarketUnavailable, company_profile, market_quote
from .security import is_admin_session

API = "/api/admin"
TEST_SYMBOL = "AAPL"
EMAIL_FIELDS = "Enter the SMTP host, port, security, and sender address."


async def bounded_json(request, limit, too_long, invalid):
    encoded = bytearray()
    async for chunk in request.stream():
        if len(encoded) + len(chunk) > limit:
            raise HTTPException(413, too_long)
        encoded.extend(chunk)
    try:
        return json.loads(encoded)
    except ValueError:
        raise HTTPException(422, invalid) from None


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

    def email_status(db):
        transport = email_transport(db, settings)
        smtp = transport.smtp if transport else None
        return {
            "source": transport.source if transport else None,
            "host": smtp.host if smtp else None, "port": smtp.port if smtp else None,
            "username": smtp.username if smtp else None,
            "sender": smtp.sender if smtp else settings.brevo_sender_email if transport else None,
            "security": smtp.security if smtp else None,
            "hasPassword": bool(smtp and smtp.password), "workerAvailable": bool(settings.broker_url),
        }

    def save_email(db, payload):
        if not isinstance(payload, dict):
            raise HTTPException(422, EMAIL_FIELDS)
        text = {name: payload.get(name, "") for name in ("host", "security", "username", "password", "sender")}
        text = {name: "" if value is None else value for name, value in text.items()}
        port = payload.get("port")
        if not all(isinstance(value, str) for value in text.values()) or type(port) is not int:
            raise HTTPException(422, EMAIL_FIELDS)
        host, username, sender = (text[name].strip() for name in ("host", "username", "sender"))
        password = text["password"]
        if not host or not sender:
            raise HTTPException(422, EMAIL_FIELDS)
        if username and not password:
            # An empty password keeps the stored one, but only for the same server and account.
            previous = saved_smtp(db, settings)
            if not previous or (previous.host, previous.username) != (host, username):
                raise HTTPException(422, "Enter the SMTP password.")
            password = previous.password
        config = SmtpConfig(host=host, port=port, security=text["security"], username=username or None,
                            password=password or None, sender=sender)
        if config.problem:
            raise HTTPException(422, config.problem)
        try:
            verify_smtp(config)
        except EmailUnavailable:
            raise HTTPException(502, "Daymark could not connect and sign in to the SMTP server. "
                                     "Check the settings and try again.") from None
        save_smtp(db, settings, config)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "The email configuration changed. Try again.") from None

    @app.get(API + "/settings")
    def admin_settings(request: Request, db: Database, user: ReadUser):
        require_admin(request, db, user)
        issuer = urlsplit(settings.oidc_issuer)
        source = "daymark" if db.get(InstanceSecret, FINNHUB_KEY) else "server" if settings.finnhub_api_key else None
        return {"finnhubSource": source, "authentikAdminUrl": f"{issuer.scheme}://{issuer.netloc}/if/admin/",
                "email": email_status(db)}

    @app.put(API + "/finnhub", status_code=204)
    async def set_finnhub(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        payload = await bounded_json(request, 1024, "The Finnhub key is too long.", "Enter a valid Finnhub API key.")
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

    @app.put(API + "/email", status_code=204)
    async def set_email(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        payload = await bounded_json(request, 4096, "The email settings are too long.", EMAIL_FIELDS)
        await run_in_threadpool(save_email, db, payload)

    @app.delete(API + "/email", status_code=204)
    def remove_email(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        stored = db.get(InstanceSecret, SMTP_CONFIG)
        if stored is not None:
            db.delete(stored)
            db.commit()

    @app.post(API + "/email/test", status_code=204)
    def test_email(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        transport = email_transport(db, settings)
        if transport is None:
            raise HTTPException(409, "Set up email before sending a test message.")
        if not user.email:
            raise HTTPException(409, "Your sign-in account has no email address to send a test message to.")
        try:
            with email_sender(settings, transport) as send:
                send(user.email, "Daymark test email",
                     "This is a test message from Daymark. Outgoing email is working.\n\n" + settings.origin)
        except EmailUnavailable:
            raise HTTPException(502, "The mail service did not accept the test message. "
                                     "Check the email settings and try again.") from None
