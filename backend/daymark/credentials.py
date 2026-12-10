import secrets
from datetime import timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import ApiCredential, McpCredential, now
from .integration_usage import EMPTY_USAGE, usage_by_id
from .security import digest, require_profile


API_PREFIX = "daymark_api_"
MCP_PREFIX = "daymark_"


class CredentialRequest(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    days: int = Field(default=30, ge=1, le=90)
    access: Literal["read", "read_write"] = "read"


def active(model):
    return model.revoked_at.is_(None), model.expires_at > now()


def credential_for_token(db, model, token, prefix):
    if not token or len(token) > 193 or not token.startswith(prefix):
        return None
    return db.scalar(select(model).where(model.digest == digest(token), *active(model)))


def mcp_credential(db, token):
    return credential_for_token(db, McpCredential, token, MCP_PREFIX)


def mount_credential_routes(app, Database, ReadUser, WriteUser):
    def mount(resource, model, prefix, secret_field):
        path = f"/api/profiles/{{profile_id}}/{resource}"

        @app.post(path, status_code=201)
        def create(profile_id: str, body: CredentialRequest, db: Database, user: WriteUser):
            require_profile(db, user, profile_id, owner=True, lock=True)
            label = body.label.strip()
            if not label:
                raise HTTPException(422, "Enter a name for this credential")
            if model is ApiCredential and body.access != "read":
                raise HTTPException(422, "API keys are read-only")
            raw = prefix + secrets.token_urlsafe(32)
            row = model(profile_id=profile_id, label=label, digest=digest(raw),
                        expires_at=now() + timedelta(days=body.days))
            if model is McpCredential:
                row.can_write = body.access == "read_write"
            db.add(row)
            db.commit()
            result = {"id": row.id, secret_field: raw, "expiresAt": row.expires_at}
            if model is McpCredential:
                result["access"] = body.access
            return result

        @app.get(path)
        def credentials(profile_id: str, db: Database, user: ReadUser):
            require_profile(db, user, profile_id, owner=True)
            rows = list(db.scalars(select(model).where(model.profile_id == profile_id, *active(model))
                                   .order_by(model.expires_at.desc(), model.id)))
            usage = usage_by_id(db, "mcp" if model is McpCredential else "api", [row.id for row in rows])
            return [{"id": row.id, "label": row.label,
                     "expiresAt": row.expires_at.astimezone(timezone.utc) if row.expires_at.tzinfo
                     else row.expires_at.replace(tzinfo=timezone.utc),
                     **usage.get(row.id, EMPTY_USAGE),
                     **({"access": "read_write" if row.can_write else "read"} if model is McpCredential else {})}
                    for row in rows]

        @app.delete(path + "/{token_id}", status_code=204)
        def revoke(profile_id: str, token_id: str, db: Database, user: WriteUser):
            require_profile(db, user, profile_id, owner=True, lock=True)
            row = db.scalar(select(model).where(model.id == token_id, model.profile_id == profile_id))
            if row and row.revoked_at is None:
                row.revoked_at = now()
            db.commit()

    mount("api-keys", ApiCredential, API_PREFIX, "key")
    mount("mcp-tokens", McpCredential, MCP_PREFIX, "token")
