import json
from functools import lru_cache
from hashlib import sha256
from hmac import compare_digest
from typing import Annotated

from fastapi import BackgroundTasks, Depends, HTTPException, Request
from joserfc import jwk, jwt
from joserfc.errors import JoseError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from .db import BankItem, now
from .plaid import PlaidError
from .security import require_profile


def mount_plaid_webhooks(app, Database, WriteUser, plaid, settings, dispatch):
    @lru_cache(maxsize=128)
    def key_for(kid, _hour):
        key = plaid.call("/webhook_verification_key/get", key_id=kid).get("key")
        if not isinstance(key, dict) or any(key.get(field) != value for field, value in (
            ("alg", "ES256"), ("kid", kid), ("kty", "EC"), ("crv", "P-256"),
        )):
            raise ValueError("Invalid verification key")
        return key

    async def signed_webhook(request: Request):
        if not settings.plaid_webhook_url:
            raise HTTPException(404, "Plaid webhooks are disabled")
        token = request.headers.get("Plaid-Verification", "")
        if not token.isascii() or len(token) > 2048 or token.count(".") != 2:
            raise HTTPException(401, "Invalid Plaid signature")
        contents = bytearray()
        async for chunk in request.stream():
            if len(contents) + len(chunk) > 65_536:
                raise HTTPException(413, "Webhook body too large")
            contents.extend(chunk)
        current = int(now().timestamp())

        def load_key(signature):
            header = signature.headers()
            kid = header.get("kid")
            if not isinstance(kid, str) or not 1 <= len(kid) <= 128 or header.get("alg") != "ES256":
                raise ValueError("Invalid verification key ID")
            key = key_for(kid, current // 3600)
            if key.get("expired_at") is not None and key["expired_at"] <= current:
                raise ValueError("Expired verification key")
            return jwk.import_key(key, "EC")

        try:
            claim = (await run_in_threadpool(jwt.decode, token, load_key, algorithms=["ES256"])).claims
            issued, body_hash = claim.get("iat"), claim.get("request_body_sha256")
            if (type(issued) is not int or not -30 <= current - issued <= 300
                    or not isinstance(body_hash, str) or not body_hash.isascii()
                    or not compare_digest(body_hash, sha256(contents).hexdigest())):
                raise ValueError("Invalid signed claims")
        except PlaidError as error:
            status = 503 if error.code in {"PLAID_NOT_CONFIGURED", "PLAID_UNAVAILABLE"} else 401
            raise HTTPException(status, "Could not verify Plaid signature") from None
        except (JoseError, TypeError, ValueError):
            raise HTTPException(401, "Invalid Plaid signature") from None
        try:
            payload = json.loads(contents)
            if not isinstance(payload, dict):
                raise ValueError
        except (ValueError, RecursionError):
            raise HTTPException(422, "Invalid Plaid webhook") from None
        return payload

    @app.post("/api/webhooks/plaid", status_code=204, include_in_schema=False)
    def webhook(payload: Annotated[dict, Depends(signed_webhook)], db: Database, background: BackgroundTasks):
        item_id = payload.get("item_id")
        event = payload.get("webhook_type"), payload.get("webhook_code")
        sync_event = event == ("TRANSACTIONS", "SYNC_UPDATES_AVAILABLE") or (
            settings.plaid_liabilities and event == ("LIABILITIES", "DEFAULT_UPDATE"))
        if not isinstance(item_id, str) or not 1 <= len(item_id) <= 180 or not sync_event:
            return
        item = db.scalar(select(BankItem).where(
            BankItem.environment == settings.plaid_environment, BankItem.provider_id == item_id,
        ).with_for_update())
        if not item or item.status in {"queued", "reconnect", "disconnected"}:
            return
        item.next_sync_at = now()
        item.status = "queued"
        db.commit()
        dispatch(background, item.id)

    @app.put("/api/profiles/{profile_id}/connections/{item_id}/webhook", status_code=204)
    def enable_webhook(profile_id: str, item_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        item = db.get(BankItem, item_id)
        if (not item or item.profile_id != profile_id or item.environment != settings.plaid_environment
                or item.status == "disconnected"):
            raise HTTPException(404, "Plaid connection not found")
        if not settings.plaid_webhook_url:
            raise HTTPException(409, "The instance does not have Plaid webhooks enabled")
        plaid.call("/item/webhook/update", access_token=plaid.open(item.token_ciphertext),
                   webhook=settings.plaid_webhook_url)
