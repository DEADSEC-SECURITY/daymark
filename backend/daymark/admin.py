"""Administrator access, Finnhub configuration, and outgoing email configuration."""

import json
import re
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from .bank_provider_clients import TELLER_SOURCE, BankProviderError, Teller, teller_signing_key
from .db import BankItem, InstanceSecret
from .asset_prices import ASSET_KEY_FIELDS
from .email_delivery import (
    SMTP_CONFIG, EmailUnavailable, SmtpConfig, email_sender, email_transport, save_smtp, saved_smtp, verify_smtp,
)
from .market_credentials import FINNHUB_KEY, finnhub_key, save_finnhub_key, save_instance_secret
from .market_prices import MarketUnavailable, company_profile, market_quote
from .runtime_integrations import BREVO_FIELDS, PLAID_FIELDS, TELLER_CONFIG, integration_status, teller_settings
from .security import is_admin_session
from .vehicle_provider import CARAPI_KEY, FLAGS, VEHICLE_SETTINGS, vehicle_admin_status

API = "/api/admin"
TEST_SYMBOL = "AAPL"
EMAIL_FIELDS = "Enter the SMTP host, port, security, and sender address."


class TellerConfiguration(BaseModel):
    application_id: str = Field(pattern=r"^app_[A-Za-z0-9_-]{1,100}$")
    environment: Literal["sandbox", "development", "production"]
    signing_key: SecretStr = Field(min_length=32, max_length=1024)
    certificate: SecretStr | None = Field(default=None, max_length=16000)
    private_key: SecretStr | None = Field(default=None, max_length=16000)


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


PROVIDER_FIELDS = {"plaid": dict(zip(("clientId", "secret"), PLAID_FIELDS)),
                   "email": dict(zip(("apiKey", "senderEmail"), BREVO_FIELDS)),
                   **{provider: {"apiKey": field} for provider, field in ASSET_KEY_FIELDS.items()}}


async def read_settings_payload(request, error):
    payload = await bounded_json(request, 1024, "The settings payload is too long.", error)
    if not isinstance(payload, dict):
        raise HTTPException(422, error)
    return payload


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
            "sender": smtp.sender if smtp else transport.brevo_sender if transport else None,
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
                "email": email_status(db), "vehicles": vehicle_admin_status(db, settings),
                "integrations": integration_status(db, settings)}

    @app.put(API + "/finnhub", status_code=204)
    async def set_finnhub(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        payload = await bounded_json(request, 1024, "The Finnhub key is too long.", "Enter a valid Finnhub API key.")
        if payload == {"useServerKey": True}:
            stored = db.get(InstanceSecret, FINNHUB_KEY)
            if stored is not None:
                db.delete(stored)
                db.commit()
            return
        key = payload.get("apiKey") if isinstance(payload, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,160}", key.strip()):
            raise HTTPException(422, "Enter a valid Finnhub API key.")
        await run_in_threadpool(save_key, db, key.strip())

    @app.put(API + "/vehicles")
    async def configure_vehicles(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        error = "Enter valid vehicle settings."
        payload = await read_settings_payload(request, error)
        flags = payload.get("flags")
        reset_flags = payload.get("useServerSettings", False)
        key = payload.get("apiKey")
        reset_key = payload.get("useServerKey", False)
        if (type(reset_flags) is not bool or type(reset_key) is not bool or (reset_flags and flags is not None)
                or (reset_key and key is not None)
                or (flags is not None and (not isinstance(flags, dict) or flags.keys() != FLAGS.keys()
                                           or any(type(value) is not bool for value in flags.values())))):
            raise HTTPException(422, error)
        if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[\x21-\x7e]{8,240}", key.strip())):
            raise HTTPException(422, "Enter a valid CarAPI.dev key.")
        for name, reset, value in ((VEHICLE_SETTINGS, reset_flags, json.dumps(flags) if flags is not None else None),
                                   (CARAPI_KEY, reset_key, key.strip() if key else None)):
            if reset:
                stored = db.get(InstanceSecret, name)
                if stored is not None:
                    db.delete(stored)
            elif value is not None:
                save_instance_secret(db, settings, name, value)
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, "The vehicle settings changed. Try again.") from None
        return vehicle_admin_status(db, settings)

    @app.put(API + "/integrations/{provider}")
    async def configure_integration(provider: str, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        fields = PROVIDER_FIELDS.get(provider)
        if fields is None:
            raise HTTPException(404, "Integration not found.")
        error = "Enter valid integration settings."
        payload = await read_settings_payload(request, error)
        reset = payload.pop("useServerSettings", False)
        if type(reset) is not bool or (reset and payload) or payload.keys() - fields.keys():
            raise HTTPException(422, error)
        if provider == "plaid" and payload and payload.keys() != fields.keys():
            raise HTTPException(422, "Enter both Plaid credentials together.")
        for name, value in payload.items():
            pattern = r"[^\s@]+@[^\s@]+\.[^\s@]+" if name == "senderEmail" else r"[\x21-\x7e]{8,240}"
            if not isinstance(value, str) or len(value.strip()) > 254 or not re.fullmatch(pattern, value.strip()):
                raise HTTPException(422, error)
            save_instance_secret(db, settings, fields[name], value.strip())
        if reset:
            for field in fields.values():
                stored = db.get(InstanceSecret, field)
                if stored is not None:
                    db.delete(stored)
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, "The integration settings changed. Try again.") from None
        return integration_status(db, settings)

    def check_teller_change(db, requested):
        previous = teller_settings(db, settings)
        if (previous.teller_application_id, previous.teller_environment) != (
                requested.teller_application_id, requested.teller_environment) and db.scalar(select(BankItem.id).where(
                BankItem.environment == TELLER_SOURCE, BankItem.status != "disconnected").limit(1)):
            raise HTTPException(409, "Disconnect existing Teller enrollments before switching application or environment.")

    @app.put(API + "/teller")
    def save_teller(body: TellerConfiguration, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        values = {"teller_" + name: value for name, value in body}
        active = settings.model_copy(update=values)
        if body.environment != "sandbox" and (not body.certificate or not body.private_key):
            raise HTTPException(422, "Supply both Teller mTLS files for live bank data.")
        try:
            teller_signing_key(body.signing_key.get_secret_value())
            with Teller(active, "").client():
                pass
        except (BankProviderError, ValueError, TypeError):
            raise HTTPException(422, "Check the Teller signing key and mTLS certificate pair.") from None
        check_teller_change(db, active)
        save_instance_secret(db, settings, TELLER_CONFIG, json.dumps({key: value.get_secret_value()
                             if isinstance(value, SecretStr) else value for key, value in values.items()}))
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, "The Teller settings changed. Try again.") from None
        return integration_status(db, settings)["teller"]

    @app.delete(API + "/teller", status_code=204)
    def reset_teller(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        check_teller_change(db, settings)
        stored = db.get(InstanceSecret, TELLER_CONFIG)
        if stored is not None:
            db.delete(stored)
            db.commit()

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
