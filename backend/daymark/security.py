import hashlib
import hmac
import secrets
from datetime import timedelta
from email.headerregistry import Address
from email.errors import HeaderParseError

from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import HTTPException, Request
from httpx import HTTPError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .db import AccountEmail, BrowserSession, Profile, User, Viewer, now

LOCAL_ISSUER = "urn:daymark:local"
COOKIE_NAME = "daymark_session"
SESSION_HOURS = 12
ADMIN_SESSION_HOURS = 1


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def csrf_token(settings, session):
    secret = settings.session_secret.get_secret_value().encode()
    return hmac.new(secret, b"daymark-csrf:" + session.encode(), hashlib.sha256).hexdigest()


def signed_in(request: Request, db, settings) -> User:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        user = db.scalar(select(User).join(BrowserSession).where(
            BrowserSession.digest == digest(token), BrowserSession.expires_at > now(),
        ))
        if user and (settings.local_enabled if user.issuer == LOCAL_ISSUER else user.issuer == settings.oidc_issuer):
            return user
    raise HTTPException(401, "Sign in to Daymark")


def is_admin_session(request: Request, db, user: User) -> bool:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return False
    return db.scalar(select(BrowserSession.digest).where(
        BrowserSession.digest == digest(token), BrowserSession.user_id == user.id,
        BrowserSession.expires_at > now(), BrowserSession.admin_until > now(),
    )) is not None


def require_csrf(request, settings):
    token = request.cookies.get(COOKIE_NAME, "")
    supplied = request.headers.get("X-Daymark-CSRF", "")
    origin = request.headers.get("Origin")
    if not token or not hmac.compare_digest(csrf_token(settings, token), supplied):
        raise HTTPException(403, "Invalid CSRF token")
    if origin and origin != settings.request_origin(request.headers.get("Host", "")):
        raise HTTPException(403, "Invalid request origin")


def require_profile(db, user, profile_id, *, owner=False, editor=False, lock=False):
    query = select(Profile).where(Profile.id == profile_id)
    profile = db.scalar(query.with_for_update() if lock else query)
    if not profile:
        raise HTTPException(404, "Profile not found")
    if profile.owner_id != user.id:
        grant = db.get(Viewer, (profile_id, user.id))
        if not grant:
            raise HTTPException(404, "Profile not found")
        if owner or (editor and not grant.can_edit):
            raise HTTPException(403, "This profile does not allow that action")
    return profile


def lock_owned_profile(db, user, profile_id, *, allow_editor=False):
    require_profile(db, user, profile_id, owner=not allow_editor, editor=allow_editor, lock=True)
    if db.bind.dialect.name == "sqlite":
        # SQLite ignores SELECT FOR UPDATE. Take the writer lock before reading mutable state.
        db.execute(update(Profile).where(Profile.id == profile_id).values(name=Profile.name))


def create_oauth(settings, client_secret=None):
    oauth = OAuth()
    oauth.register(
        name="authentik", client_id=settings.oidc_client_id,
        client_secret=client_secret if client_secret is not None else settings.oidc_client_secret.get_secret_value(),
        server_metadata_url=settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration",
        client_kwargs={"scope": "openid profile email", "code_challenge_method": "S256"},
    )
    return oauth.authentik


def create_session(db, settings, claims, *, queue_email=False):
    subject = claims.get("sub")
    if not settings.oidc_issuer or claims.get("iss") != settings.oidc_issuer or not isinstance(subject, str) or not 0 < len(subject) <= 255:
        raise HTTPException(401, "The identity provider returned an invalid identity")
    email = claims.get("email") if claims.get("email_verified") is True else None
    email = email.strip().lower() if isinstance(email, str) and len(email) <= 320 else None
    name = str(claims.get("name") or claims.get("preferred_username") or email or "Daymark user")[:160]
    return start_session(db, settings, settings.oidc_issuer, subject, name, email,
                         admin=claims.get("daymark_admin") is True, queue_email=queue_email)


def start_session(db, settings, issuer, subject, name, email, *, admin, queue_email):
    query = select(User).where(User.issuer == issuer, User.subject == subject).with_for_update()
    user = db.scalar(query)
    if not user:
        try:
            with db.begin_nested():
                user = User(issuer=issuer, subject=subject, name=name, email=email,
                            needs_welcome_email=queue_email)
                db.add(user)
                db.flush()
                profile = Profile(owner_id=user.id, name=name)
                db.add(profile)
                db.flush()
                from .ledger import seed_categories
                seed_categories(db, profile.id)
        except IntegrityError:
            user = db.scalar(query)
            if user is None:
                raise
    user.name = name
    user.email = email
    token = secrets.token_urlsafe(32)
    time = now()
    admin_until = time + timedelta(hours=ADMIN_SESSION_HOURS) if admin else None
    if admin_until is None:
        db.execute(update(BrowserSession).where(
            BrowserSession.user_id == user.id, BrowserSession.admin_until.is_not(None),
        ).values(admin_until=None))
    db.add(BrowserSession(digest=digest(token), user_id=user.id, admin_until=admin_until,
                          expires_at=time + timedelta(hours=SESSION_HOURS)))
    if queue_email and settings.broker_url and email:
        try:
            recipient = Address(addr_spec=email)
        except (ValueError, HeaderParseError):
            recipient = None
        if recipient and recipient.domain and recipient.addr_spec == email:
            db.add(AccountEmail(user_id=user.id, recipient=email, welcome=user.needs_welcome_email,
                                created_at=time, next_attempt_at=time))
            user.needs_welcome_email = False
    return token


def session_response(db, settings, token, response):
    db.commit()
    response.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax",
                        secure=settings.secure_cookie, max_age=SESSION_HOURS * 3600)
    return response


async def oidc_claims(oauth, request):
    try:
        token = await oauth.authorize_access_token(request)
    except (OAuthError, HTTPError, ValueError, KeyError):
        raise HTTPException(401, "Authentik could not complete sign-in") from None
    claims = token.get("userinfo")
    if not token.get("id_token") or not claims:
        raise HTTPException(401, "Authentik did not return a verified ID token")
    return claims
