import json
import re
import secrets
from calendar import monthrange
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from httpx import HTTPError
from kombu.exceptions import OperationalError as BrokerError
from pydantic import BaseModel, Field
from sqlalchemy import Text, and_, cast, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from starlette.middleware.sessions import SessionMiddleware

from .admin import mount_admin, read_settings_payload
from .account_sharing import mount_account_sharing
from .config import Settings, get_settings
from .credentials import MCP_PREFIX, mcp_credential, mount_credential_routes
from .exports import mount_exports
from .fx import REFERENCE_CURRENCIES, CurrencyConversion, currency_preferences, primary_conversion
from .integration_api import mount_integration_api
from .integration_reads import item_json
from .receipt_storage import ReceiptStorage, ReceiptStorageError, logger as receipt_logger
from .runtime_integrations import PLAID_FIELDS, SSO_SECRET, provider_value
from .db import MANUAL_SOURCE, TELLER_SOURCE, Account, BankItem, BrowserSession, Category, InstanceSecret, LinkSession, Profile, Rule, Transaction, TransactionSplit, User, Viewer, now, session_factory
from .ibkr import IBKR_SOURCE
from .bank_connections import ENABLE_SOURCE, connection_sources, mount_bank_connections, revoke_provider, sync_connection
from .ledger import account_json, category_json, find_category, remember, rule_json, time_value, transaction_json
from .mcp_actions import TOOL_SCOPE_KEY, DelegatedAction, McpAccess
from .mcp_server import create_mcp
from .local_auth import mount_local_auth
from .market_credentials import read_instance_secret, save_instance_secret
from .plaid import Plaid, PlaidError
from .rate_limit import IntegrationRateLimit
from .reporting_ledger import effective_category, effective_ledger, first_report_tag, income_part, report_tag_filter, valid_split_ids
from .security import COOKIE_NAME, LOCAL_ISSUER, create_oauth, create_session, csrf_token, digest, is_admin_session, oidc_claims, require_csrf, require_profile, session_response, signed_in


class ViewerRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    can_edit: bool | None = None


class ViewerRole(BaseModel):
    can_edit: bool


class CategoryAssignment(BaseModel):
    category_id: str | None
    remember: bool = False


class AccountNickname(BaseModel):
    nickname: str | None = Field(max_length=120)


class AccountArchive(BaseModel):
    archived: bool


class CurrencyPreferences(BaseModel):
    currency: str
    enabled: bool


class RateDay(BaseModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    date: date


class DisplayRatesInput(BaseModel):
    days: list[RateDay] = Field(max_length=500)


class LinkRequest(BaseModel):
    reconnect_item_id: str | None = Field(default=None, min_length=1, max_length=36)


def create_app(settings: Settings | None = None, *, factory=None, plaid=None, oauth=None, receipt_storage=None):
    settings = settings or get_settings()
    factory = factory or session_factory(settings.database_url)
    plaid = plaid or Plaid(settings, factory=factory)
    if settings.oidc_issuer:
        oauth = oauth or create_oauth(settings)
    if receipt_storage is None:
        receipt_storage = ReceiptStorage.from_settings(settings)
    @asynccontextmanager
    async def lifespan(_):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Daymark", version="0.1.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret.get_secret_value(),
                       session_cookie="daymark_oidc", max_age=600, same_site="lax", https_only=settings.secure_cookie)

    def database():
        with factory() as db:
            yield db

    Database = Annotated[object, Depends(database)]

    def delegated_user(request, db, *, write=False):
        delegated = request.scope.get(TOOL_SCOPE_KEY)
        if delegated is None:
            return None
        if (not isinstance(delegated, DelegatedAction)
                or request.scope["route"].path != delegated.action.api_path
                or request.method != delegated.action.method
                or request.path_params.get("profile_id") != delegated.access.profile_id
                or ((write or delegated.action.write_access) and not delegated.access.can_write)):
            raise HTTPException(403, "MCP credential is not authorized for this operation")
        owner = db.scalar(select(User).join(Profile, Profile.owner_id == User.id)
                          .where(Profile.id == delegated.access.profile_id))
        if owner is None:
            raise HTTPException(404, "Profile not found")
        return owner

    def read_user(request: Request, db: Database):
        if owner := delegated_user(request, db):
            return owner
        return signed_in(request, db, settings)

    def write_user(request: Request, db: Database):
        if owner := delegated_user(request, db, write=True):
            return owner
        user = signed_in(request, db, settings)
        require_csrf(request, settings)
        return user

    ReadUser = Annotated[User, Depends(read_user)]
    WriteUser = Annotated[User, Depends(write_user)]

    integration_limit = IntegrationRateLimit()

    @app.middleware("http")
    async def privacy(request, call_next):
        path = request.url.path.rstrip("/")
        if (path in {"/mcp", "/api/v1"} or path.startswith("/api/v1/")
                or (path.startswith("/api/profiles/") and path.endswith(("/vehicles/decode", "/vehicles/plate", "/vehicles/estimate")))):
            retry = integration_limit.check(request.client.host if request.client else "",
                                            request.headers.get("Authorization", ""))
            if retry:
                return JSONResponse({"detail": "Too many integration requests"}, status_code=429,
                                    headers={"Retry-After": str(retry), "Cache-Control": "no-store"})
        if request.url.path == "/mcp":
            bearer = request.headers.get("Authorization", "")
            access = None
            if bearer.startswith("Bearer " + MCP_PREFIX) and len(bearer) <= 200:
                from starlette.concurrency import run_in_threadpool

                def authorized():
                    with factory() as db:
                        credential = mcp_credential(db, bearer[7:])
                        return McpAccess(credential.profile_id, credential.can_write, credential.id) if credential else None
                access = await run_in_threadpool(authorized)
            if not access:
                return JSONResponse({"detail": "A valid Daymark credential is required"}, status_code=401,
                                    headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"})
            origin = request.headers.get("Origin")
            if origin and origin != settings.request_origin(request.headers.get("Host", "")):
                return JSONResponse({"detail": "Invalid request origin"}, status_code=403)
            request.state.daymark_mcp_access = access
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(PlaidError)
    async def handle_plaid(_, error):
        status = 503 if error.code == "PLAID_NOT_CONFIGURED" else 502
        return JSONResponse({"detail": "Plaid could not complete the request", "code": error.code}, status_code=status)

    @app.exception_handler(ReceiptStorageError)
    async def handle_receipt_storage(_, error):
        receipt_logger.warning("%s", error)
        return JSONResponse({"detail": "Receipt storage is temporarily unavailable"}, status_code=503)

    @app.get("/api/health")
    def health(db: Database):
        db.execute(text("select 1"))
        return {"status": "ok"}

    if settings.local_enabled:
        mount_local_auth(app, Database, ReadUser, WriteUser, settings, factory)

    def active_oauth(db):
        if not settings.oidc_issuer:
            raise HTTPException(404, "SSO is disabled")
        secret = None if settings.sso_environment_only else read_instance_secret(db, settings, SSO_SECRET)
        return create_oauth(settings, secret) if secret is not None else oauth

    @app.get("/api/auth/options")
    def auth_options():
        return {"local": settings.local_enabled, "sso": bool(settings.oidc_issuer),
                "passwordRecoveryUrl": settings.oidc_flow_url(settings.oidc_recovery_path)}

    @app.get("/api/auth/login")
    async def login(request: Request, db: Database):
        origin = settings.request_origin(request.headers.get("Host", ""))
        return await active_oauth(db).authorize_redirect(
            request, origin + "/api/auth/callback", nonce=secrets.token_urlsafe(24),
        )

    @app.post("/api/admin/sso/verify")
    async def begin_sso_verification(request: Request, db: Database, user: WriteUser):
        if not is_admin_session(request, db, user):
            raise HTTPException(403, "Sign in with a Daymark administrator account to continue.")
        if not settings.oidc_issuer or user.issuer != settings.oidc_issuer:
            raise HTTPException(403, "Sign in with an SSO administrator account.")
        if settings.sso_environment_only:
            raise HTTPException(409, "SSO credentials are locked to the server environment.")
        message = "Enter a valid Authentik client secret."
        body = await read_settings_payload(request, message)
        use_server = body == {"useServerSecret": True}
        candidate = settings.oidc_client_secret.get_secret_value() if use_server else body.get("clientSecret")
        if not isinstance(candidate, str) or not re.fullmatch(r"[\x21-\x7e]{8,500}", candidate):
            raise HTTPException(422, message)
        state = secrets.token_urlsafe(24)
        origin = settings.request_origin(request.headers.get("Host", ""))
        try:
            response = await create_oauth(settings, candidate).authorize_redirect(
                request, origin + "/api/auth/callback", state=state, nonce=secrets.token_urlsafe(24), prompt="login",
            )
        except HTTPError:
            raise HTTPException(502, "Authentik could not start verification.") from None
        pending_name = "oidc_pending:" + user.id
        active = db.get(InstanceSecret, SSO_SECRET)
        save_instance_secret(db, settings, pending_name, json.dumps({
            "secret": candidate, "state": state, "useServer": use_server,
            "base": digest(active.ciphertext) if active else None, "expires": now().timestamp() + 600,
        }))
        db.commit()
        request.session["daymark_sso_verify"] = {"state": state, "user": user.id}
        return {"url": response.headers["Location"]}

    async def verify_sso(request, db, marker):
        request.session.pop("daymark_sso_verify", None)
        name = "oidc_pending:" + marker["user"]
        raw = read_instance_secret(db, settings, name)
        if raw is None or settings.sso_environment_only:
            return RedirectResponse("/admin/users?sso=failed", status_code=303)
        pending = json.loads(raw)
        try:
            if pending["state"] != marker["state"] or pending.get("expires", 0) < now().timestamp():
                raise HTTPException(409)
            user = signed_in(request, db, settings)
            if user.id != marker["user"] or not is_admin_session(request, db, user):
                raise HTTPException(403)
            claims = await oidc_claims(create_oauth(settings, pending["secret"]), request)
            if (claims.get("iss") != settings.oidc_issuer or claims.get("sub") != user.subject
                    or claims.get("daymark_admin") is not True):
                raise HTTPException(403)
            # Read the pending version again under lock after Authentik returns.
            staged = db.get(InstanceSecret, name, with_for_update=True, populate_existing=True)
            active = db.get(InstanceSecret, SSO_SECRET, with_for_update=True, populate_existing=True)
            if (staged is None or read_instance_secret(db, settings, name) != raw
                    or pending["base"] != (digest(active.ciphertext) if active else None)):
                raise HTTPException(409)
            if pending["useServer"]:
                if active:
                    db.delete(active)
            else:
                save_instance_secret(db, settings, SSO_SECRET, pending["secret"])
            db.delete(staged)
            db.commit()
        except (HTTPException, IntegrityError):
            db.rollback()
            staged = db.get(InstanceSecret, name, with_for_update=True)
            if staged is not None and pending["state"] == marker["state"] and read_instance_secret(db, settings, name) == raw:
                db.delete(staged)
                db.commit()
            return RedirectResponse("/admin/users?sso=failed", status_code=303)
        return RedirectResponse("/admin/users?sso=verified", status_code=303)

    @app.get("/api/auth/callback")
    async def callback(request: Request, db: Database):
        if not settings.oidc_issuer:
            raise HTTPException(404, "SSO is disabled")
        marker = request.session.get("daymark_sso_verify")
        if marker and request.query_params.get("state") == marker["state"]:
            return await verify_sso(request, db, marker)
        claims = await oidc_claims(active_oauth(db), request)
        token = create_session(db, settings, claims, queue_email=True)
        return session_response(db, settings, token, RedirectResponse("/overview", status_code=303))

    @app.get("/api/session")
    def session(request: Request, db: Database, user: ReadUser):
        profiles = db.execute(select(Profile, Viewer.can_edit).outerjoin(Viewer, and_(
            Viewer.profile_id == Profile.id, Viewer.user_id == user.id,
        )).where(
            (Profile.owner_id == user.id) | Viewer.user_id.is_not(None)
        ).order_by((Profile.owner_id != user.id), Profile.name, Profile.id))
        return {"user": {"id": user.id, "name": user.name}, "admin": is_admin_session(request, db, user),
                "local": user.issuer == LOCAL_ISSUER, "emailVerified": bool(user.email),
                "currencyDisplay": currency_preferences(user),
                "profiles": [{"id": profile.id, "name": profile.name, "owner": profile.owner_id == user.id,
                              "canEdit": profile.owner_id == user.id or bool(can_edit)} for profile, can_edit in profiles],
                "csrfToken": csrf_token(settings, request.cookies[COOKIE_NAME]),
                "plaidEnvironment": settings.plaid_environment,
                "plaidConfigured": all(provider_value(db, settings, key) for key in PLAID_FIELDS)}

    @app.put("/api/preferences/currency")
    def set_currency_preferences(body: CurrencyPreferences, db: Database, user: WriteUser):
        if body.currency not in REFERENCE_CURRENCIES:
            raise HTTPException(422, "Choose a supported display currency.")
        user.primary_currency, user.show_primary_currency = body.currency, body.enabled
        db.commit()
        return currency_preferences(user)

    @app.post("/api/preferences/currency/rates")
    def currency_rates(body: DisplayRatesInput, user: ReadUser):
        conversion = CurrencyConversion(user.primary_currency, now().date())
        values = {}
        for source, day in {(item.currency, item.date) for item in body.days}:
            result = conversion.value(1, source, day)
            values[source + "/" + day.isoformat()] = str(result[0]) if result else None
        return {"currency": conversion.currency, "values": values}

    @app.post("/api/logout", status_code=204)
    def logout(request: Request, db: Database, _: WriteUser):
        session = db.get(BrowserSession, digest(request.cookies[COOKIE_NAME]))
        if session:
            db.delete(session)
        db.commit()
        response = Response(status_code=204)
        response.delete_cookie(COOKIE_NAME, httponly=True, secure=settings.secure_cookie, samesite="lax")
        return response

    @app.get("/api/profiles/{profile_id}/snapshot")
    def snapshot(profile_id: str, db: Database, user: ReadUser, limit: int = Query(250, ge=1, le=500)):
        profile = require_profile(db, user, profile_id)
        owner = profile.owner_id == user.id
        items = db.scalars(select(BankItem).where(
            BankItem.profile_id == profile_id, BankItem.environment != MANUAL_SOURCE,
        ).order_by(BankItem.institution))
        accounts = [account_json(account, item) for account, item in db.execute(
            select(Account, BankItem).join(BankItem, Account.item_id == BankItem.id)
            .where(Account.profile_id == profile_id).order_by(Account.name, Account.id))]
        today = now().date()
        conversion = primary_conversion(user, today)
        if conversion:
            for account in accounts:
                if account["balance"] is not None:
                    account["displayValue"] = conversion.minor(account["balance"], account["currency"], today)
                if account.get("statement") is not None:
                    account["displayStatement"] = conversion.minor(account["statement"], account["currency"], today)
        rows = db.scalars(select(Transaction).where(Transaction.profile_id == profile_id)
                          .order_by(Transaction.date.desc(), Transaction.id).limit(limit))
        categories = db.scalars(select(Category).where(Category.profile_id == profile_id,
                                Category.archived_at.is_(None)).order_by(Category.position, Category.id))
        rules = list(db.scalars(select(Rule).where(Rule.profile_id == profile_id).order_by(Rule.phrase))) if owner else []
        viewers = list(db.execute(select(User, Viewer.can_edit).join(Viewer).where(
            Viewer.profile_id == profile_id).order_by(User.name))) if owner else []
        return {"id": profile.id, "name": profile.name, "owner": owner, "accounts": accounts,
                "transactions": [transaction_json(row, include_import_details=owner, conversion=conversion) for row in rows],
                "categories": [category_json(row) for row in categories], "rules": [rule_json(row) for row in rules],
                "connections": [{"id": item.id, **item_json(item)} for item in items],
                "viewers": [{"id": person.id, "name": person.name, "canEdit": can_edit} for person, can_edit in viewers]}

    @app.get("/api/profiles/{profile_id}/transactions")
    def history(profile_id: str, db: Database, user: ReadUser, request: Request, limit: int = Query(100, ge=1, le=100),
                account: str = Query("", max_length=36), category: str = Query("", max_length=36),
                query: str = Query("", max_length=250), month: str = Query("", pattern=r"^(?:[0-9]{4}-(?:0[1-9]|1[0-2]))?$"),
                currency: str = Query("", max_length=12), posted_only: bool = False,
                start: date | None = None, end: date | None = None,
                merchant: str = Query("", max_length=250), exact_merchant: str = Query("", max_length=250),
                tag: str = Query("", max_length=32), primary_tag: str | None = Query(None, max_length=32),
                flow: Literal["income", "spending"] | None = None,
                after: str = Query("", max_length=47)):
        profile = require_profile(db, user, profile_id)
        access = request.scope.get(TOOL_SCOPE_KEY)
        include_private = profile.owner_id == user.id and (access is None or access.access.can_write)
        if (tag or primary_tag is not None) and not include_private:
            raise HTTPException(403, "Transaction tags are private to the profile owner")
        conditions = [Transaction.profile_id == profile_id]
        if start and end and end < start:
            raise HTTPException(422, "Choose an end date after the start date")
        if start:
            conditions.append(Transaction.date >= start)
        if end:
            conditions.append(Transaction.date <= end)
        if account:
            conditions.append(Transaction.account_id == account)
        if currency:
            conditions.append(Transaction.currency == currency)
        merchant_name = func.coalesce(Transaction.merchant_override, Transaction.merchant)
        if merchant:
            conditions.append(merchant_name.icontains(merchant.strip(), autoescape=True))
        if exact_merchant:
            conditions.append(merchant_name == exact_merchant)
        if tag.strip():
            conditions.append(report_tag_filter(db, Transaction.tags, tag))
        if primary_tag is not None:
            first = first_report_tag(Transaction.tags)
            conditions.append(first == func.lower(primary_tag) if primary_tag else first.is_(None))
        choices = select(Category.id).where(Category.profile_id == profile_id,
                                           or_(Category.id == category, Category.parent_id == category))
        ledger_category = effective_category()
        if posted_only or flow:
            ledger = effective_ledger(profile_id, start or date.min, end or date.max, currency or None)
            parts = (select(ledger.c.transaction_id).outerjoin(Category, and_(
                Category.profile_id == ledger.c.profile_id, Category.id == ledger.c.category_id,
            )).where(or_(Category.kind != "transfer", Category.id.is_(None) & ledger.c.transfer.is_(False))))
            if category:
                parts = parts.where(ledger.c.category_id.is_(None) if category == "uncategorized"
                                    else ledger.c.category_id.in_(choices))
            if flow:
                income = income_part(ledger)
                parts = parts.where(income if flow == "income" else ~income)
            conditions.append(Transaction.id.in_(parts))
        elif category:
            split_ids = valid_split_ids(profile_id)
            linked = Transaction.refund_category_id.is_not(None)
            primary = ledger_category.is_(None) if category == "uncategorized" else ledger_category.in_(choices)
            split = select(TransactionSplit.transaction_id).where(
                TransactionSplit.profile_id == profile_id, TransactionSplit.category_id.in_(choices),
                TransactionSplit.transaction_id.in_(split_ids),
            )
            conditions.append(or_(primary & (linked | Transaction.id.not_in(split_ids)), ~linked & Transaction.id.in_(split)))
        if query.strip():
            query = query.strip()
            common = [Transaction.merchant.icontains(query, autoescape=True), Transaction.merchant_override.icontains(query, autoescape=True), Transaction.description.icontains(query, autoescape=True),
                Transaction.account_id.in_(select(Account.id).where(Account.profile_id == profile_id, or_(
                    Account.nickname.icontains(query, autoescape=True), Account.name.icontains(query, autoescape=True)))),
                ledger_category.in_(select(Category.id).where(Category.profile_id == profile_id, Category.name.icontains(query, autoescape=True)))]
            if include_private:
                common.append(cast(Transaction.tags, Text).icontains(query, autoescape=True))
            if query.lower() in "uncategorized":
                common.append(ledger_category.is_(None))
            conditions.append(or_(*common))
        if month:
            try:
                first = date.fromisoformat(month + "-01")
                last = date(first.year, first.month, monthrange(first.year, first.month)[1])
            except ValueError:
                raise HTTPException(422, "Choose a valid month") from None
            conditions.append(Transaction.date.between(first, last))
        if after:
            try:
                day, row_id = after.split("/", 1)
                day = date.fromisoformat(day)
                if len(row_id) != 36:
                    raise ValueError
            except ValueError:
                raise HTTPException(422, "Invalid transaction page") from None
            conditions.append(or_(Transaction.date < day, (Transaction.date == day) & (Transaction.id > row_id)))
        rows = list(db.scalars(select(Transaction).where(*conditions).order_by(Transaction.date.desc(), Transaction.id).limit(limit + 1)))
        conversion = primary_conversion(user, now().date())
        page = [transaction_json(row, include_import_details=include_private, conversion=conversion) for row in rows[:limit]]
        if include_private:
            from .refunds import ledger_refunds
            from .reimbursements import ledger_reimbursements
            badges = ledger_refunds(db, profile_id, rows[:limit])
            reimbursements = ledger_reimbursements(db, profile_id, rows[:limit])
            for item in page:
                if item["id"] in badges:
                    item["refund"] = badges[item["id"]]
                if item["id"] in reimbursements:
                    item["reimbursement"] = reimbursements[item["id"]]
        return {"rows": page, "nextAfter": f"{rows[limit - 1].date}/{rows[limit - 1].id}" if len(rows) > limit else None}

    @app.get("/api/profiles/{profile_id}/transactions/{transaction_id}")
    def transaction_by_id(profile_id: str, transaction_id: str, db: Database, user: ReadUser, request: Request):
        profile = require_profile(db, user, profile_id)
        row = db.scalar(select(Transaction).where(Transaction.profile_id == profile_id, Transaction.id == transaction_id))
        if row is None:
            raise HTTPException(404, "Transaction not found")
        access = request.scope.get(TOOL_SCOPE_KEY)
        include_private = profile.owner_id == user.id and (access is None or access.access.can_write)
        result = transaction_json(row, conversion=primary_conversion(user, now().date()), include_import_details=include_private)
        if include_private:
            from .reimbursements import ledger_reimbursements
            badge = ledger_reimbursements(db, profile_id, [row]).get(row.id)
            if badge:
                result["reimbursement"] = badge
        return result

    @app.patch("/api/profiles/{profile_id}/accounts/{account_id}")
    def rename_account(profile_id: str, account_id: str, body: AccountNickname, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        account = db.scalar(select(Account).where(Account.profile_id == profile_id, Account.id == account_id))
        if not account:
            raise HTTPException(404, "Account not found")
        account.nickname = (body.nickname or "").strip() or None
        item = db.get(BankItem, account.item_id)
        db.commit()
        return account_json(account, item)

    @app.put("/api/profiles/{profile_id}/accounts/{account_id}/archive")
    def archive_account(profile_id: str, account_id: str, body: AccountArchive, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        account = db.scalar(select(Account).where(Account.profile_id == profile_id, Account.id == account_id))
        if account is None:
            raise HTTPException(404, "Account not found")
        if body.archived != (account.archived_at is not None):
            account.archived_at = now() if body.archived else None
        item = db.get(BankItem, account.item_id)
        db.commit()
        return account_json(account, item)

    def dispatch(background, item_id):
        if settings.broker_url:
            from celery import Celery
            producer = Celery(broker=settings.broker_url.get_secret_value())
            try:
                producer.send_task("daymark.sync", args=[item_id], retry=False, ignore_result=True)
            except (OSError, BrokerError):
                # The scheduled sweep picks up committed rows even when the broker is temporarily unavailable.
                pass
            finally:
                producer.close()
        else:
            background.add_task(sync_connection, factory, plaid, item_id)

    @app.put("/api/profiles/{profile_id}/connections/ibkr", status_code=202)
    async def connect_ibkr(profile_id: str, request: Request, db: Database, user: WriteUser,
                           background: BackgroundTasks):
        try:
            details = await request.json()
        except (ValueError, UnicodeError):
            details = None
        require_profile(db, user, profile_id, owner=True, lock=True)
        if not isinstance(details, dict) or not all(
            isinstance(details.get(key), str) and re.fullmatch(r"[0-9]{1,64}", details[key])
            for key in ("query", "token")
        ):
            raise HTTPException(422, "Enter the numeric Flex Query ID and Flex Web Service token.")
        item = db.scalar(select(BankItem).where(
            BankItem.profile_id == profile_id, BankItem.environment == IBKR_SOURCE))
        if item is None:
            item = BankItem(profile_id=profile_id, environment=IBKR_SOURCE, provider_id=profile_id,
                            institution="Interactive Brokers")
            db.add(item)
        item.token_ciphertext = plaid.seal(json.dumps({key: details[key] for key in ("query", "token")}))
        item.cursor = None
        item.status, item.next_sync_at, item.error_code = "queued", now(), None
        db.commit()
        dispatch(background, item.id)
        return {"id": item.id, **item_json(item)}

    @app.delete("/api/profiles/{profile_id}/connections/{item_id}", status_code=204)
    def disconnect(profile_id: str, item_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        item = db.scalar(select(BankItem).where(
            BankItem.id == item_id, BankItem.profile_id == profile_id,
            BankItem.environment.in_((*connection_sources(settings), TELLER_SOURCE)),
        ))
        if item is None:
            raise HTTPException(404, "Connection not found")
        if item.status != "disconnected":
            if item.environment == settings.plaid_environment:
                plaid.remove(plaid.open(item.token_ciphertext))
            elif item.environment == ENABLE_SOURCE:
                revoke_provider(db, plaid, item)
            item.status, item.token_ciphertext, item.cursor, item.error_code = "disconnected", "", None, None
            db.commit()

    @app.post("/api/profiles/{profile_id}/links", status_code=201)
    def launch_link(profile_id: str, db: Database, user: WriteUser, body: LinkRequest | None = None):
        require_profile(db, user, profile_id, owner=True, lock=True)
        item_id = body.reconnect_item_id if body else None
        access_token = None
        if item_id:
            item = db.scalar(select(BankItem).where(BankItem.id == item_id, BankItem.profile_id == profile_id,
                                                    BankItem.environment == settings.plaid_environment))
            if not item or item.status == "disconnected":
                raise HTTPException(404, "Bank connection not found")
            if item.status != "reconnect":
                raise HTTPException(409, "This bank connection does not need reconnecting")
            access_token = plaid.open(item.token_ciphertext)
        result = plaid.start_link(profile_id, access_token=access_token)
        url = urlsplit(result["hosted_link_url"])
        if url.scheme != "https" or url.hostname not in {"secure.plaid.com", "secure.sandbox.plaid.com", "cdn.plaid.com"} or url.username:
            raise PlaidError("PLAID_BAD_HOSTED_LINK")
        row = LinkSession(profile_id=profile_id, token_ciphertext=plaid.seal(result["link_token"]),
                          expires_at=time_value(result["expiration"]), reconnect_item_id=item_id)
        db.add(row)
        db.commit()
        return {"id": row.id, "url": result["hosted_link_url"]}

    @app.post("/api/profiles/{profile_id}/links/{link_id}/complete")
    def complete_link(profile_id: str, link_id: str, db: Database, user: WriteUser, background: BackgroundTasks):
        require_profile(db, user, profile_id, owner=True, lock=True)
        row = db.scalar(select(LinkSession).where(LinkSession.id == link_id, LinkSession.profile_id == profile_id,
                                                  LinkSession.provider == "plaid")
                        .with_for_update())
        if not row:
            raise HTTPException(404, "Connection session not found")
        if row.item_id:
            return {"state": "reconnected" if row.reconnect_item_id else "linked"}
        if not row.token_ciphertext or not db.scalar(select(LinkSession.id).where(
                LinkSession.id == row.id, LinkSession.expires_at > now())):
            raise HTTPException(410, "Connection session expired")
        result, finished = plaid.link_result(plaid.open(row.token_ciphertext))
        if row.reconnect_item_id:
            if not finished:
                return {"state": "pending"}
            item = db.scalar(select(BankItem).where(BankItem.id == row.reconnect_item_id,
                                                    BankItem.profile_id == profile_id,
                                                    BankItem.environment == settings.plaid_environment))
            if not item or item.status == "disconnected":
                raise HTTPException(404, "Bank connection not found")
            if not plaid.restored(plaid.open(item.token_ciphertext), item.provider_id):
                return {"state": "closed"}
            item.status, item.next_sync_at, item.error_code = "queued", now(), None
            row.item_id, row.token_ciphertext = item.id, None
            db.commit()
            dispatch(background, item.id)
            return {"state": "reconnected"}
        if not result:
            return {"state": "closed" if finished else "pending"}
        exchange = plaid.exchange(result["public_token"])
        metadata = result.get("institution") or (result.get("metadata") or {}).get("institution") or {}
        item = BankItem(profile_id=profile_id, environment=settings.plaid_environment,
                        provider_id=exchange["item_id"], token_ciphertext=plaid.seal(exchange["access_token"]),
                        institution=str(metadata.get("name") or "Connected institution")[:200])
        db.add(item)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "This connection already exists") from None
        row.item_id = item.id
        row.token_ciphertext = None
        db.commit()
        dispatch(background, item.id)
        return {"state": "linked"}

    @app.post("/api/profiles/{profile_id}/sync", status_code=202)
    def manual_sync(profile_id: str, db: Database, user: WriteUser, background: BackgroundTasks):
        require_profile(db, user, profile_id, owner=True, lock=True)
        items = list(db.scalars(select(BankItem).where(
            BankItem.profile_id == profile_id, BankItem.environment.in_(connection_sources(settings)),
            BankItem.status.not_in(("reconnect", "disconnected")))))
        for item in items:
            item.status, item.next_sync_at = "queued", now()
        db.commit()
        for item in items:
            dispatch(background, item.id)
        return {"queued": len(items)}

    @app.post("/api/profiles/{profile_id}/viewers", status_code=201)
    def grant(profile_id: str, body: ViewerRequest, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        targets = list(db.scalars(select(User).where(
            User.issuer == user.issuer, User.email == body.email.strip().lower(), User.id != user.id
        ).limit(2)))
        if len(targets) != 1:
            raise HTTPException(404, "No matching verified Daymark user")
        target = targets[0]
        grant = db.get(Viewer, (profile_id, target.id))
        if grant is None:
            grant = Viewer(profile_id=profile_id, user_id=target.id, can_edit=bool(body.can_edit))
            db.add(grant)
        elif body.can_edit is not None:
            grant.can_edit = body.can_edit
        db.commit()
        return {"id": target.id, "name": target.name, "canEdit": grant.can_edit}

    @app.delete("/api/profiles/{profile_id}/viewers/{viewer_id}", status_code=204)
    def revoke(profile_id: str, viewer_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        viewer = db.get(Viewer, (profile_id, viewer_id))
        if viewer:
            db.delete(viewer)
        db.commit()

    @app.put("/api/profiles/{profile_id}/viewers/{viewer_id}", status_code=204)
    def update_viewer_role(profile_id: str, viewer_id: str, body: ViewerRole, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        viewer = db.get(Viewer, (profile_id, viewer_id))
        if not viewer:
            raise HTTPException(404, "Profile member not found")
        viewer.can_edit = body.can_edit
        db.commit()

    @app.patch("/api/profiles/{profile_id}/transactions/{transaction_id}")
    def set_category(profile_id: str, transaction_id: str, body: CategoryAssignment, db: Database, user: WriteUser):
        profile = require_profile(db, user, profile_id, editor=True, lock=True)
        if body.remember and profile.owner_id != user.id:
            raise HTTPException(403, "Only the owner can save a new categorization rule")
        row = db.scalar(select(Transaction).where(Transaction.profile_id == profile_id, Transaction.id == transaction_id))
        if not row:
            raise HTTPException(404, "Transaction not found")
        if row.refund_category_id is not None:
            raise HTTPException(422, "Change the category on the original purchase for this linked refund.")
        if body.category_id:
            find_category(db, profile_id, body.category_id, assignable=True)
        row.category_id = body.category_id
        row.category_source, row.category_reason = "manual", None
        remembered = bool(body.remember and body.category_id and remember(db, row, body.category_id))
        db.commit()
        return {"transaction": transaction_json(row), "remembered": remembered}

    mount_credential_routes(app, Database, ReadUser, WriteUser)
    mount_account_sharing(app, Database, ReadUser, WriteUser)
    mount_exports(app, Database, ReadUser, factory)
    mount_integration_api(app, Database)
    from .settings_routes import mount_settings_routes
    mount_settings_routes(app, Database, ReadUser, WriteUser)
    from .monarch_import import mount_monarch_routes
    mount_monarch_routes(app, settings, Database, ReadUser, WriteUser)
    from .planning import mount_planning_routes
    mount_planning_routes(app, Database, ReadUser, WriteUser)
    from .transaction_details import mount_transaction_details
    mount_transaction_details(app, Database, ReadUser, WriteUser, factory, receipt_storage)
    from .budget_settings import mount_budget_settings
    from .card_rewards import mount_card_rewards
    from .debts import mount_debt_routes
    from .debt_documents import mount_debt_documents
    from .debt_payoff_routes import mount_debt_payoff
    from .debt_people import mount_debt_people
    from .goals import mount_goals_routes
    from .investments import mount_investments
    from .manual_accounts import mount_manual_accounts
    from .vehicles import mount_vehicles
    from .manual_holdings import mount_manual_holdings
    from .overview import mount_overview_routes
    from .physical_assets import mount_physical_assets
    from .portfolio import mount_portfolio
    from .recurring import mount_recurring_routes
    from .notifications import mount_notifications
    from .plaid_webhooks import mount_plaid_webhooks
    from .push import mount_push
    from .refunds import mount_refunds
    from .reimbursements import mount_reimbursements
    from .reports import mount_reports_routes
    from .review import mount_review_routes
    from .taxes import mount_taxes
    from .warranties import mount_warranties
    from .receipt_ocr import mount_receipt_ocr

    mount_budget_settings(app, Database, WriteUser)
    mount_card_rewards(app, Database, ReadUser, WriteUser)
    mount_debt_routes(app, Database, ReadUser, WriteUser)
    mount_debt_people(app, Database, ReadUser, WriteUser)
    mount_debt_documents(app, Database, ReadUser, WriteUser, factory, receipt_storage)
    mount_debt_payoff(app, Database, ReadUser, WriteUser)
    mount_goals_routes(app, Database, ReadUser, WriteUser)
    mount_investments(app, Database, ReadUser)
    mount_manual_accounts(app, Database, WriteUser)
    mount_vehicles(app, Database, ReadUser, WriteUser, settings)
    mount_manual_holdings(app, Database, ReadUser, WriteUser, settings)
    mount_overview_routes(app, Database, ReadUser)
    mount_physical_assets(app, Database, ReadUser, WriteUser, factory, receipt_storage)
    mount_portfolio(app, Database, ReadUser, settings)
    mount_admin(app, Database, ReadUser, WriteUser, settings)
    from .ai_routes import mount_ai_routes
    mount_ai_routes(app, Database, ReadUser, WriteUser, settings)
    mount_bank_connections(app, Database, ReadUser, WriteUser, plaid, settings, dispatch)
    mount_recurring_routes(app, Database, ReadUser, WriteUser)
    mount_notifications(app, Database, ReadUser, WriteUser, settings)
    mount_plaid_webhooks(app, Database, WriteUser, plaid, settings, dispatch)
    mount_push(app, Database, ReadUser, WriteUser, settings)
    mount_refunds(app, Database, ReadUser, WriteUser)
    mount_reimbursements(app, Database, ReadUser, WriteUser)
    mount_reports_routes(app, Database, ReadUser, WriteUser)
    mount_taxes(app, Database, ReadUser, WriteUser)
    mount_warranties(app, Database, ReadUser, WriteUser, factory, receipt_storage)
    mount_receipt_ocr(app, Database, ReadUser, WriteUser)
    mount_review_routes(app, Database, ReadUser, WriteUser, settings)
    mcp = create_mcp(app, factory, settings.origin, settings.public_origin)
    from .assistant import mount_assistant
    mount_assistant(app, Database, ReadUser, WriteUser, settings, mcp.actions)
    app.router.routes.extend(mcp.streamable_http_app().routes)
    return app
