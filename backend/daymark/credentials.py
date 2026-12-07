import secrets
from datetime import timedelta, timezone

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import ApiCredential, McpCredential, now
from .security import digest, require_profile


API_PREFIX = "daymark_api_"
MCP_PREFIX = "daymark_"


class CredentialRequest(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    days: int = Field(default=30, ge=1, le=90)


def active(model):
    return model.revoked_at.is_(None), model.expires_at > now()


def credential_profile(db, model, token, prefix):
    if not token or len(token) > 193 or not token.startswith(prefix):
        return None
    return db.scalar(select(model.profile_id).where(model.digest == digest(token), *active(model)))


def mount_credential_routes(app, Database, ReadUser, WriteUser):
    def mount(resource, model, prefix, secret_field):
        path = f"/api/profiles/{{profile_id}}/{resource}"

        @app.post(path, status_code=201)
        def create(profile_id: str, body: CredentialRequest, db: Database, user: WriteUser):
            require_profile(db, user, profile_id, owner=True, lock=True)
            label = body.label.strip()
            if not label:
                raise HTTPException(422, "Enter a name for this credential")
            raw = prefix + secrets.token_urlsafe(32)
            row = model(profile_id=profile_id, label=label, digest=digest(raw),
                        expires_at=now() + timedelta(days=body.days))
            db.add(row)
            db.commit()
            return {"id": row.id, secret_field: raw, "expiresAt": row.expires_at}

        @app.get(path)
        def credentials(profile_id: str, db: Database, user: ReadUser):
            require_profile(db, user, profile_id, owner=True)
            rows = db.scalars(select(model).where(model.profile_id == profile_id, *active(model))
                              .order_by(model.expires_at.desc(), model.id))
            return [{"id": row.id, "label": row.label,
                     "expiresAt": row.expires_at.astimezone(timezone.utc) if row.expires_at.tzinfo
                     else row.expires_at.replace(tzinfo=timezone.utc)} for row in rows]

        @app.delete(path + "/{token_id}", status_code=204)
        def revoke(profile_id: str, token_id: str, db: Database, user: WriteUser):
            require_profile(db, user, profile_id, owner=True, lock=True)
            row = db.scalar(select(model).where(model.id == token_id, model.profile_id == profile_id))
            if row and row.revoked_at is None:
                row.revoked_at = now()
            db.commit()

    mount("api-keys", ApiCredential, API_PREFIX, "key")
    mount("mcp-tokens", McpCredential, MCP_PREFIX, "token")
