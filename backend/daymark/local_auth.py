"""Server-provisioned administrators and invite-only local sign-in."""

import argparse
import logging
from datetime import timedelta, timezone
from email.errors import HeaderParseError
from email.headerregistry import Address
from getpass import getpass
import re
import secrets
from threading import BoundedSemaphore

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from fastapi import BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from .admin import bounded_json, require_admin
from .config import get_settings
from .db import BrowserSession, LocalAccount, User, now, session_factory
from .email_delivery import EmailUnavailable, email_sender, email_transport
from .rate_limit import IntegrationRateLimit
from .security import LOCAL_ISSUER, digest, session_response, start_session

PASSWORD_RULE = "Choose a password of 15 to 256 characters."
INVALID_INVITE = "This invitation is invalid or expired. Ask an administrator for a new one."
DUPLICATE = "That email already has a local account or pending invitation."
ADMIN_PATH = "/api/admin/users"
# Bound memory across concurrent password checks, including unknown accounts.
hash_slots = BoundedSemaphore(4)


def email_address(value):
    email = value.strip().lower() if isinstance(value, str) else ""
    if email.isascii() and len(email) <= 254 and re.fullmatch(r"[^\s@<>]+@[^\s@<>]+", email):
        try:
            address = Address(addr_spec=email)
            if address.domain and address.addr_spec == email:
                return email
        except (ValueError, HeaderParseError):
            pass
    raise HTTPException(422, "Enter a valid email address.")


def password_hash(password):
    if not isinstance(password, str) or not 15 <= len(password) <= 256 or not password.strip() or not password.isprintable():
        raise HTTPException(422, PASSWORD_RULE)
    with hash_slots:
        kdf = Argon2id(salt=secrets.token_bytes(16), length=32, iterations=3, lanes=1, memory_cost=32 * 1024)
        return kdf.derive_phc_encoded(password.encode())


def verify_password(encoded, password):
    with hash_slots:
        try:
            Argon2id.verify_phc_encoded(password.encode(), encoded)
        except InvalidKey:
            return False
        return True


async def payload(request: Request):
    message = "Enter valid account details."
    data = await bounded_json(request, 8192, message, message)
    if not isinstance(data, dict) or any(not isinstance(v, str) or not v.isprintable() for v in data.values()):
        raise HTTPException(422, message)
    return data


def send_link(db, settings, account, *, purpose="invite"):
    transport = email_transport(db, settings)
    if not transport:
        raise HTTPException(409, "Email delivery is off. Ask an administrator to configure Admin → Email.")
    token = secrets.token_urlsafe(32)
    account.link_digest = digest(token)
    account.link_expires_at = now() + (timedelta(hours=24) if purpose == "invite" else timedelta(minutes=30))
    db.flush()
    site = settings.public_origin or settings.origin
    if purpose == "verify":
        subject = "Verify your Daymark email"
        message = f"Enter this verification code in Daymark settings within 30 minutes.\n\n{token}"
    elif purpose == "reset":
        subject = "Reset your Daymark password"
        message = f"Choose a new password within 30 minutes.\n\n{site}/sign-in#reset={token}"
    else:
        subject = "You’re invited to Daymark"
        message = (f"Set your password to join Daymark as {account.email}. This link expires in 24 hours."
                   f"\n\n{site}/sign-in#invite={token}")
    with email_sender(settings, transport) as send:
        send(account.email, subject, message + "\n\nIf you weren’t expecting this message, you can ignore it.")


def send_invitation(db, settings, account):
    try:
        send_link(db, settings, account)
    except EmailUnavailable:
        raise HTTPException(502, "Daymark couldn’t send the invitation. Check Admin → Email and try again.") from None


def send_reset(factory, settings, email):
    # Run after the generic response, with an independent transaction.
    try:
        with factory.begin() as db:
            account = db.scalar(select(LocalAccount).where(
                LocalAccount.email == email, LocalAccount.email_verified,
                LocalAccount.password_hash.is_not(None)).with_for_update())
            if account:
                send_link(db, settings, account, purpose="reset")
    except (EmailUnavailable, HTTPException):
        logging.getLogger(__name__).warning("Password reset email could not be delivered")


def revoke_sessions(db, account):
    ids = select(User.id).where(User.issuer == LOCAL_ISSUER, User.subject == account.id)
    db.execute(delete(BrowserSession).where(BrowserSession.user_id.in_(ids)))


def replace_password(db, account, encoded, *, temporary):
    account.password_hash = encoded
    account.must_change = temporary
    account.link_digest = account.link_expires_at = None
    revoke_sessions(db, account)


def mount_local_auth(app, Database, ReadUser, WriteUser, settings, factory):
    limiter = IntegrationRateLimit()
    dummy = password_hash(secrets.token_urlsafe(32))

    async def credentials(request: Request):
        if request.headers.get("origin") != settings.request_origin(request.headers.get("host", "")):
            raise HTTPException(403, "Invalid request origin")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "Send JSON")
        retry = limiter.check_login(request.client.host if request.client else "")
        if retry:
            raise HTTPException(429, "Too many attempts. Try again in a minute.", headers={"Retry-After": str(retry)})
        return await payload(request)

    def complete(db, account):
        token = start_session(db, settings, LOCAL_ISSUER, account.id, account.name,
                              account.email if account.email_verified else None,
                              admin=account.admin, queue_email=True)
        return session_response(db, settings, token, JSONResponse({"signedIn": True}))

    @app.post("/api/auth/local")
    def login(db: Database, body=Depends(credentials)):
        password = body.get("password", "")
        account = db.scalar(select(LocalAccount).where(
            LocalAccount.email == email_address(body.get("email"))).with_for_update())
        encoded = account.password_hash if account else None
        if not verify_password(encoded or dummy, password) or not encoded:
            raise HTTPException(401, "Incorrect email or password.")
        if account.must_change:
            if "newPassword" not in body:
                return {"changeRequired": True}
            if password == body["newPassword"]:
                raise HTTPException(422, "Choose a different password.")
            replacement = password_hash(body["newPassword"])
            changed = db.execute(update(LocalAccount).where(
                LocalAccount.id == account.id, LocalAccount.password_hash == encoded, LocalAccount.must_change,
            ).values(password_hash=replacement, must_change=False, link_digest=None, link_expires_at=None))
            if not changed.rowcount:
                raise HTTPException(409, "This temporary password has already been used.")
        return complete(db, account)

    @app.post("/api/auth/forgot", status_code=202)
    def forgot(background: BackgroundTasks, db: Database, body=Depends(credentials)):
        email = email_address(body.get("email"))
        if not email_transport(db, settings):
            raise HTTPException(409, "Email delivery is off. Ask your administrator for a temporary password.")
        if not limiter.check_recovery(email):
            background.add_task(send_reset, factory, settings, email)
        return {"requested": True}

    @app.post("/api/auth/reset", status_code=204)
    def reset(db: Database, body=Depends(credentials)):
        encoded = password_hash(body.get("password"))
        account = db.scalar(update(LocalAccount).where(
            LocalAccount.link_digest == digest(body.get("token", "")),
            LocalAccount.link_expires_at > now(), LocalAccount.password_hash.is_not(None),
            LocalAccount.email_verified,
        ).values(password_hash=encoded, must_change=False, link_digest=None, link_expires_at=None)
            .returning(LocalAccount))
        if account is None:
            raise HTTPException(400, "This reset link is invalid or expired. Request another link.")
        revoke_sessions(db, account)
        db.commit()

    @app.post("/api/auth/verify-email", status_code=204)
    def verify_email(db: Database, user: WriteUser, body=Depends(credentials)):
        if user.issuer != LOCAL_ISSUER or user.email:
            raise HTTPException(409, "This account does not need email verification.")
        account = db.get(LocalAccount, user.subject, with_for_update=True)
        if not account or account.email_verified or account.must_change:
            raise HTTPException(409, "Sign in again to continue.")
        if "code" not in body:
            if limiter.check_recovery(account.email):
                raise HTTPException(429, "Wait a minute before requesting another code.")
            try:
                send_link(db, settings, account, purpose="verify")
            except EmailUnavailable:
                raise HTTPException(502, "Daymark couldn’t send the verification email.") from None
        else:
            updated = db.execute(update(LocalAccount).where(
                LocalAccount.id == account.id, LocalAccount.link_digest == digest(body["code"].strip()),
                LocalAccount.link_expires_at > now(), LocalAccount.email_verified.is_(False),
            ).values(email_verified=True, link_digest=None, link_expires_at=None)
                .execution_options(synchronize_session=False))
            if not updated.rowcount:
                raise HTTPException(400, "This code is invalid or expired.")
            user.email = account.email
        db.commit()

    @app.post("/api/auth/password", status_code=204)
    def change_password(db: Database, user: WriteUser, body=Depends(credentials)):
        if user.issuer != LOCAL_ISSUER:
            raise HTTPException(403, "Use your SSO provider to change your password.")
        account = db.get(LocalAccount, user.subject, with_for_update=True)
        current = body.get("password", "")
        if not account or not account.password_hash or not verify_password(account.password_hash, current):
            raise HTTPException(403, "Incorrect current password.")
        if current == body.get("newPassword"):
            raise HTTPException(422, "Choose a different password.")
        replace_password(db, account, password_hash(body.get("newPassword")), temporary=False)
        db.commit()

    @app.post("/api/auth/accept")
    def accept(db: Database, body=Depends(credentials)):
        encoded = password_hash(body.get("password"))
        account = db.scalar(update(LocalAccount).where(
            LocalAccount.link_digest == digest(body.get("token", "")),
            LocalAccount.link_expires_at > now(), LocalAccount.password_hash.is_(None),
        ).values(password_hash=encoded, email_verified=True, link_digest=None, link_expires_at=None)
            .returning(LocalAccount))
        if account is None:
            raise HTTPException(400, INVALID_INVITE)
        return complete(db, account)

    @app.get(ADMIN_PATH)
    def users(request: Request, db: Database, user: ReadUser):
        require_admin(request, db, user)

        def status(row):
            if row.link_expires_at and not row.password_hash:
                expiry = row.link_expires_at
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
                return "Invited" if expiry > now() else "Expired"
            return "Temporary password" if row.must_change else "Active"

        return [{"id": row.id, "email": row.email, "name": row.name, "admin": row.admin,
                 "status": status(row)}
                for row in db.scalars(select(LocalAccount).order_by(LocalAccount.email))]

    @app.post(ADMIN_PATH, status_code=201)
    def create(request: Request, db: Database, user: WriteUser, body=Depends(payload)):
        require_admin(request, db, user)
        name = body.get("name", "").strip()
        if not 1 <= len(name) <= 160 or set(body) - {"name", "email", "password"}:
            raise HTTPException(422, "Enter a name and email for the new user.")
        account = LocalAccount(email=email_address(body.get("email")), name=name)
        db.add(account)
        try:
            if "password" in body:
                account.password_hash = password_hash(body["password"])
                account.must_change = True
            else:
                send_invitation(db, settings, account)
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, DUPLICATE) from None
        return {"id": account.id}

    @app.post(ADMIN_PATH + "/{account_id}/temporary-password", status_code=204)
    def temporary_password(account_id: str, request: Request, db: Database, user: WriteUser, body=Depends(payload)):
        require_admin(request, db, user)
        account = db.get(LocalAccount, account_id, with_for_update=True)
        if not account or account.admin or not account.password_hash:
            raise HTTPException(403, "Choose an existing non-administrator local user.")
        replace_password(db, account, password_hash(body.get("password")), temporary=True)
        db.commit()

    @app.post(ADMIN_PATH + "/{account_id}/resend", status_code=204)
    def resend(account_id: str, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        account = db.get(LocalAccount, account_id, with_for_update=True)
        if not account or account.password_hash:
            raise HTTPException(404, "Pending invitation not found.")
        send_invitation(db, settings, account)
        db.commit()

    @app.delete(ADMIN_PATH + "/{account_id}/invitation", status_code=204)
    def revoke(account_id: str, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        result = db.execute(delete(LocalAccount).where(
            LocalAccount.id == account_id, LocalAccount.password_hash.is_(None)))
        if not result.rowcount:
            raise HTTPException(404, "Pending invitation not found.")
        db.commit()


def manage(db, action, email, name, password):
    email = email_address(email)
    encoded = password_hash(password)
    account = db.scalar(select(LocalAccount).where(LocalAccount.email == email).with_for_update())
    if action == "create-admin":
        if account:
            raise HTTPException(409, DUPLICATE)
        if not name or not name.isprintable() or len(name) > 160:
            raise HTTPException(422, "Enter a name up to 160 characters.")
        db.add(LocalAccount(email=email, name=name, admin=True, password_hash=encoded, email_verified=True))
    else:
        if not account or not account.password_hash:
            raise HTTPException(404, "Local account not found.")
        replace_password(db, account, encoded, temporary=not account.admin)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["create-admin", "reset-password"])
    args = parser.parse_args()
    settings = get_settings()
    if not settings.local_enabled:
        raise SystemExit("Local sign-in is disabled.")
    email = input("Email: ")
    name = input("Name: ").strip() if args.action == "create-admin" else None
    password = getpass("Password (15 to 256 characters): ")
    if password != getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    try:
        with session_factory(settings.database_url).begin() as db:
            manage(db, args.action, email, name, password)
    except HTTPException as error:
        raise SystemExit(error.detail) from None
    print("Local account saved.")


if __name__ == "__main__":
    main()
