import base64
import json
import logging
from hashlib import sha256
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .db import PushDevice, now
from .notifications import profile_alerts
from .security import lock_owned_profile, require_profile


logger = logging.getLogger(__name__)


def push_key(settings):
    if not settings.broker_url or not settings.push_private_key:
        return None
    return ec.derive_private_key(int.from_bytes(decode_key(settings.push_private_key.get_secret_value(), 32)), ec.SECP256R1())


def decode_key(value, size):
    raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if len(raw) != size:
        raise ValueError("Invalid Web Push key")
    return raw


def trusted_endpoint(value):
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        provider = host in {"fcm.googleapis.com", "updates.push.services.mozilla.com"} or host.endswith(".push.apple.com")
        return (provider and url.scheme == "https" and url.netloc.lower() == host and bool(url.path.strip("/"))
                and not url.fragment and value.isascii() and value == value.strip()
                and not any(ord(char) < 32 for char in value))
    except ValueError:
        return False


class DeviceEndpoint(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)


class DeviceKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=100)
    auth: str = Field(min_length=1, max_length=32)


class Subscribe(DeviceEndpoint):
    keys: DeviceKeys


def mount_push(app, Database, ReadUser, WriteUser, settings):
    path = "/api/profiles/{profile_id}/push"
    private = push_key(settings)
    public = (base64.urlsafe_b64encode(private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
              .decode().rstrip("=") if private else None)
    cipher = Fernet(settings.encryption_key.get_secret_value())

    @app.get(path)
    def push_settings(profile_id: str, db: Database, user: ReadUser,
                      device: str = Query("", pattern=r"^(?:[0-9a-f]{64})?$")):
        require_profile(db, user, profile_id, owner=True)
        active = db.get(PushDevice, device) if device else None
        return {"publicKey": public, "active": bool(active and active.profile_id == profile_id)}

    @app.put(path, status_code=204)
    def subscribe(profile_id: str, body: Subscribe, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        if not public:
            raise HTTPException(409, "Push notifications are disabled on this server.")
        if not trusted_endpoint(body.endpoint):
            raise HTTPException(422, "This browser push provider is unsupported.")
        try:
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode_key(body.keys.p256dh, 65))
            decode_key(body.keys.auth, 16)
        except ValueError:
            raise HTTPException(422, "The browser supplied invalid subscription keys.") from None
        key = sha256(body.endpoint.encode()).hexdigest()
        device = db.get(PushDevice, key)
        if device and device.profile_id != profile_id:
            raise HTTPException(409, "This browser subscription belongs to another Daymark profile.")
        if device is None:
            count = db.scalar(select(func.count()).select_from(PushDevice).where(PushDevice.profile_id == profile_id))
            if count >= 10:
                raise HTTPException(409, "This profile has reached the limit of 10 notification devices.")
            device = PushDevice(id=key, profile_id=profile_id)
            db.add(device)
        device.ciphertext = cipher.encrypt(body.model_dump_json().encode()).decode()
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, "This browser subscription was registered by another request.") from None

    @app.delete(path, status_code=204)
    def unsubscribe(profile_id: str, body: DeviceEndpoint, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        device = db.get(PushDevice, sha256(body.endpoint.encode()).hexdigest(), with_for_update=True)
        if device and device.profile_id == profile_id:
            db.delete(device)
        db.commit()


def deliver_push(factory, settings):
    private = push_key(settings)
    if not private:
        return
    from py_vapid import Vapid
    from pywebpush import WebPushException, webpush
    from requests import RequestException, Session

    class PushSession(Session):
        def post(self, url, **kwargs):
            return super().post(url, allow_redirects=False, **kwargs)

    vapid = Vapid()
    vapid.private_key = private
    cipher = Fernet(settings.encryption_key.get_secret_value())
    today = now().date()
    with factory() as db:
        ids = list(db.scalars(select(PushDevice.id).order_by(PushDevice.profile_id, PushDevice.id)))
    with PushSession() as session:
        session.trust_env = False
        for key in ids:
            with factory.begin() as db:
                device = db.get(PushDevice, key, with_for_update=True)
                if device is None:
                    continue
                items = profile_alerts(db, device.profile_id, today)
                urgent = [item["id"] for item in items if item["urgent"]]
                digest = device.last_digest_on is None or (today - device.last_digest_on).days >= 7
                if not (items and digest) and not (set(urgent) - set(device.sent_alerts)):
                    device.sent_alerts = urgent
                    continue
                try:
                    subscription = json.loads(cipher.decrypt(device.ciphertext.encode()))
                    if not trusted_endpoint(subscription["endpoint"]):
                        continue
                    webpush(subscription_info=subscription, vapid_private_key=vapid,
                            vapid_claims={"sub": "mailto:" + settings.push_contact_email},
                            ttl=3600, timeout=10, requests_session=session, data=json.dumps({
                                "notification": {"title": "Daymark", "body": "You have reminders to review.",
                                                 "tag": "daymark-reminders", "data": {"onActionClick": {
                                                     "default": {"operation": "navigateLastFocusedOrOpen",
                                                                 "url": "/settings/notifications"},
                                                 }}},
                            }))
                except WebPushException as error:
                    if error.response is not None and error.response.status_code in {404, 410}:
                        db.delete(device)
                    else:
                        logger.warning("A browser push provider did not accept a Daymark notification")
                    continue
                except (InvalidToken, ValueError, KeyError, RequestException):
                    logger.warning("Could not deliver a Daymark browser notification")
                    continue
                if digest:
                    device.last_digest_on = today
                device.sent_alerts = urgent
