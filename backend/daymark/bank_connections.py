"""Profile-scoped consent, synchronization and reconnect for additional banks."""

from datetime import datetime, timedelta, timezone
import json
import re
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import BackgroundTasks, HTTPException, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .bank_provider_clients import (
    ENABLE_SOURCE, HISTORY_DAYS, PROVIDER_PAYLOAD_ERRORS, BankProviderError,
    EnableBanking, currency_code, fingerprint, text_value,
)
from .db import TELLER_SOURCE, BankItem, EnableBankingSettings, LinkSession, Profile, now
from .enable_reconciliation import reconcile_bookings
from .ibkr import IBKR_SOURCE, sync_connection as sync_existing_connection
from .ledger import persist_transactions, save_accounts
from .plaid import PlaidError
from .security import require_profile

ENABLE_CALLBACK = "/api/bank-connections/enable-banking/callback"


class EnableCredentials(BaseModel):
    application_id: UUID
    private_key: SecretStr = Field(min_length=400, max_length=16_000)


class LinkStart(BaseModel):
    reconnect_item_id: UUID | None = None


class EnableLinkStart(LinkStart):
    country: str = Field(pattern=r"^[A-Z]{2}$")
    bank: str = Field(min_length=1, max_length=200)


def connection_sources(settings):
    return (settings.plaid_environment, IBKR_SOURCE, ENABLE_SOURCE)


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def enable_client(db, plaid, profile_id):
    config = db.get(EnableBankingSettings, profile_id)
    if config is None:
        raise BankProviderError("ENABLE_BANKING_NOT_CONFIGURED")
    return EnableBanking(config.application_id, plaid.open(config.key_ciphertext))


def load_credential(plaid, value):
    return json.loads(plaid.open(value))


def revoke_provider(db, plaid, item):
    details = load_credential(plaid, item.token_ciphertext)
    try:
        enable_client(db, plaid, item.profile_id).revoke(details["session_id"])
    except BankProviderError as error:
        if not error.reconnect:
            raise


def sync_connection(factory, plaid, item_id):
    with factory() as db:
        item = db.get(BankItem, item_id)
        if item is None:
            return False
        profile, provider = item.profile_id, item.environment
    if provider == TELLER_SOURCE:
        return False
    if provider != ENABLE_SOURCE:
        return sync_existing_connection(factory, plaid, item_id)

    with factory.begin() as db:
        db.scalar(select(Profile).where(Profile.id == profile).with_for_update())
        item = db.get(BankItem, item_id, with_for_update=True)
        if not item or item.status in {"reconnect", "disconnected"} or aware(item.next_sync_at) > now():
            return False
        secret = item.token_ciphertext
        last_import = item.last_import_at
        lease = now() + timedelta(minutes=20)
        item.next_sync_at = lease

    failure = None
    try:
        credential = load_credential(plaid, secret)
        # Overlap posted transactions to catch delayed and corrected postings.
        earliest = now().date() - timedelta(days=HISTORY_DAYS)
        since = max(earliest, last_import.date() - timedelta(days=14)) if last_import else earliest
        expiry = datetime.fromisoformat(credential["expires"])
        if aware(expiry) <= now():
            raise BankProviderError("ENABLE_BANKING_CONSENT_EXPIRED", reconnect=True)
        with factory() as db:
            client = enable_client(db, plaid, profile)
        accounts, entries = client.fetch(credential, since)
    except BankProviderError as error:
        failure = error
    except PROVIDER_PAYLOAD_ERRORS:
        failure = BankProviderError("BANK_PROVIDER_BAD_DATA")

    with factory.begin() as db:
        db.scalar(select(Profile).where(Profile.id == profile).with_for_update())
        item = db.get(BankItem, item_id, with_for_update=True)
        if not item or item.token_ciphertext != secret or aware(item.next_sync_at) != lease:
            return False
        if failure is None:
            try:
                with db.begin_nested():
                    mapped = save_accounts(db, item, accounts, snapshot_source=provider)
                    reconcile_bookings(db, item, mapped, entries, since)
                    persist_transactions(db, item, mapped, [{"added": entries}])
            except (PlaidError, *PROVIDER_PAYLOAD_ERRORS):
                failure = BankProviderError("BANK_PROVIDER_BAD_DATA")
        if failure:
            item.status, item.error_code = ("reconnect" if failure.reconnect else "retry"), failure.code
            item.next_sync_at = now() + timedelta(hours=6 if failure.code.endswith("RATE_LIMIT") else 1)
            return False
        item.status, item.error_code = "ready", None
        item.last_import_at = now()
        item.next_sync_at = now() + timedelta(hours=12)
    return True


def reconnect_item(db, profile_id, provider, item_id):
    if not item_id:
        return None
    found = db.scalar(select(BankItem).where(BankItem.id == str(item_id), BankItem.profile_id == profile_id,
                                             BankItem.environment == provider).with_for_update())
    if found is None or found.status == "disconnected":
        raise HTTPException(404, "Bank connection not found")
    return found


def require_link(db, profile_id, link_id, provider):
    session = db.scalar(select(LinkSession).where(LinkSession.id == str(link_id), LinkSession.provider == provider,
                                                   LinkSession.profile_id == profile_id).with_for_update()
                        .execution_options(populate_existing=True))
    if not session:
        raise HTTPException(404, "Bank connection session not found")
    if aware(session.expires_at) <= now():
        raise HTTPException(410, "Bank authorization expired. Start the connection again.")
    return session


def finish_link(db, plaid, profile_id, session, provider_id, institution, credential, existing=None):
    if existing is None:
        existing = BankItem(profile_id=profile_id, environment=session.provider, provider_id=provider_id,
                            institution=institution[:200])
        db.add(existing)
    existing.token_ciphertext = plaid.seal(json.dumps(credential))
    existing.country = credential.get("country")
    existing.consent_expires_at = datetime.fromisoformat(credential["expires"]) if credential.get("expires") else None
    existing.status, existing.error_code, existing.next_sync_at = "queued", None, now()
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This bank connection already exists") from None
    session.item_id, session.token_ciphertext = existing.id, None
    db.commit()
    return existing.id


def enable_accounts(rows, bank, previous):
    accounts = []
    for row in rows:
        if not row.get("uid"):
            continue
        primary = row["identification_hash"]
        if not isinstance(primary, str) or not primary:
            raise ValueError("Missing account identifier")
        matches = [old for old in previous if old["identification"] == primary]
        if len(matches) > 1 or (previous and not matches):
            raise ValueError("The selected accounts differ from the original connection")
        identity = matches[0]["id"] if matches else fingerprint(bank, primary)
        if any(entry["id"] == identity for entry in accounts):
            raise ValueError("Account identity is ambiguous")
        iban = text_value((row.get("account_id") or {}).get("iban"))
        code = row.get("currency")
        code = currency_code(code) if code and code != "XXX" else None
        if matches and code and matches[0]["currency"] and code != matches[0]["currency"]:
            raise ValueError("The account currency changed")
        accounts.append({"id": identity, "identification": primary, "uid": str(UUID(row["uid"])),
                         "currency": code, "name": text_value(row.get("product"), bank)[:200],
                         "type": row.get("cash_account_type"), "mask": iban[-4:] if iban else None})
    if not accounts or (previous and len(accounts) != len(previous)):
        raise ValueError("Authorize the same accounts to reconnect")
    return accounts


def mount_bank_connections(app, Database, ReadUser, WriteUser, plaid, settings, dispatch):
    base = "/api/profiles/{profile_id}/bank-providers"

    @app.exception_handler(RequestValidationError)
    async def connector_validation(request, error):
        # Pydantic includes rejected input in errors by default. Hide bank tokens and PEM contents.
        route = getattr(request.scope.get("route"), "path", None)
        if route == base + "/enable-banking":
            return JSONResponse({"detail": "Check the bank provider settings and try again."}, status_code=422)
        return await request_validation_exception_handler(request, error)

    @app.exception_handler(BankProviderError)
    async def provider_error(_, error):
        status = 503 if error.code.endswith("NOT_CONFIGURED") else 502
        return JSONResponse({"detail": "The bank provider could not complete the request.",
                             "code": error.code}, status_code=status)

    @app.get(base)
    def status(profile_id: str, request: Request, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        enable = db.get(EnableBankingSettings, profile_id)
        return {"enableBanking": {"configured": enable is not None,
                                  "callback": settings.request_origin(request.headers.get("host", "")) + ENABLE_CALLBACK}}

    @app.put(base + "/enable-banking", status_code=204)
    def save_enable_settings(profile_id: str, body: EnableCredentials, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        config = db.get(EnableBankingSettings, profile_id)
        raw_key = body.private_key.get_secret_value()
        try:
            client = EnableBanking(str(body.application_id), raw_key)
        except (ValueError, TypeError):
            raise HTTPException(422, "Paste the RSA private key for your Enable Banking application.") from None
        if config and config.application_id != str(body.application_id) and db.scalar(select(BankItem.id).where(
            BankItem.profile_id == profile_id, BankItem.environment == ENABLE_SOURCE, BankItem.status != "disconnected",
        ).limit(1)):
            raise HTTPException(409, "Disconnect the existing Enable Banking connections before replacing this application.")
        client.request("GET", "/application")
        if config is None:
            config = EnableBankingSettings(profile_id=profile_id)
            db.add(config)
        config.application_id, config.key_ciphertext = str(body.application_id), plaid.seal(raw_key)
        db.commit()

    @app.get(base + "/enable-banking/institutions")
    def institutions(profile_id: str, db: Database, user: ReadUser, country: str = Query(pattern=r"^[A-Z]{2}$")):
        require_profile(db, user, profile_id, owner=True)
        rows = enable_client(db, plaid, profile_id).banks(country)
        return sorted({str(row["name"]) for row in rows})

    @app.post(base + "/enable-banking/links", status_code=201)
    def start_enable(profile_id: str, body: EnableLinkStart, request: Request, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        target = reconnect_item(db, profile_id, ENABLE_SOURCE, body.reconnect_item_id)
        if target:
            old = load_credential(plaid, target.token_ciphertext)
            if (body.country, body.bank) != (old["country"], target.institution):
                raise HTTPException(409, "Reconnect the original institution.")
        client = enable_client(db, plaid, profile_id)
        choice = next((row for row in client.banks(body.country) if row["name"] == body.bank), None)
        if choice is None:
            raise HTTPException(422, "Choose an available institution.")
        session = LinkSession(profile_id=profile_id, provider=ENABLE_SOURCE, expires_at=now() + timedelta(minutes=20),
                              reconnect_item_id=target.id if target else None,
                              token_ciphertext=plaid.seal(json.dumps({"bank": body.bank, "country": body.country})))
        db.add(session)
        db.flush()
        redirect = settings.request_origin(request.headers.get("host", "")) + ENABLE_CALLBACK
        launched = client.authorize(choice, session.id, redirect)
        url = urlsplit(launched["url"])
        if url.scheme != "https" or url.netloc != "auth.enablebanking.com":
            raise BankProviderError("ENABLE_BANKING_BAD_REDIRECT")
        db.commit()
        return {"id": session.id, "url": launched["url"]}

    @app.get(ENABLE_CALLBACK, include_in_schema=False)
    def enable_callback(db: Database, user: ReadUser, background: BackgroundTasks, state: UUID,
                        code: str | None = Query(default=None, max_length=2048)):
        session = db.get(LinkSession, str(state))
        if not session or session.provider != ENABLE_SOURCE:
            raise HTTPException(404, "Bank connection session not found")
        profile_id = session.profile_id
        require_profile(db, user, profile_id, owner=True, lock=True)
        session = require_link(db, profile_id, state, ENABLE_SOURCE)
        if not code or session.item_id or not session.token_ciphertext:
            status = "connected" if session.item_id else "cancelled"
            if not session.item_id and session.token_ciphertext:
                session.token_ciphertext = None
                db.commit()
            return RedirectResponse("/accounts?bankConnection=" + status, status_code=303)
        request = load_credential(plaid, session.token_ciphertext)
        target = reconnect_item(db, profile_id, ENABLE_SOURCE, session.reconnect_item_id)
        prior = load_credential(plaid, target.token_ciphertext) if target else {}
        client = enable_client(db, plaid, profile_id)
        consent = client.complete(code)
        try:
            consent_id = str(UUID(consent["session_id"]))
            bank = consent["aspsp"]
            if (bank["name"], bank["country"]) != (request["bank"], request["country"]):
                raise ValueError("Bank authorization does not match this connection")
            accounts = enable_accounts(consent["accounts"], request["bank"], prior.get("accounts", []))
            expires = aware(datetime.fromisoformat(consent["access"]["valid_until"]))
            if expires <= now():
                raise ValueError("Bank authorization expired")
            if not target:
                existing = db.scalars(select(BankItem).where(
                    BankItem.profile_id == profile_id, BankItem.environment == ENABLE_SOURCE,
                    BankItem.institution == request["bank"], BankItem.status != "disconnected"))
                authorized = {entry["id"] for entry in accounts}
                if any(authorized.intersection(row["id"] for row in load_credential(plaid, item.token_ciphertext)["accounts"])
                       for item in existing):
                    raise ValueError("These accounts already have an Enable Banking connection")
        except PROVIDER_PAYLOAD_ERRORS:
            if isinstance(consent.get("session_id"), str):
                try:
                    client.revoke(consent["session_id"])
                except (*PROVIDER_PAYLOAD_ERRORS, BankProviderError):
                    pass
            session.token_ciphertext = None
            db.commit()
            return RedirectResponse("/accounts?bankConnection=account-selection", status_code=303)
        info = {"session_id": consent_id, "accounts": accounts, "country": request["country"], "expires": expires.isoformat()}
        item_id = finish_link(db, plaid, profile_id, session, consent_id, request["bank"], info, target)
        dispatch(background, item_id)
        if prior:
            try:
                client.revoke(prior["session_id"])
            except BankProviderError:
                pass
        return RedirectResponse("/accounts?bankConnection=connected", status_code=303)
