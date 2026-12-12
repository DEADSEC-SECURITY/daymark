"""Admin provider setup and owner-scoped AI task preferences."""

import json
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from .admin import bounded_json
from .ai_categorization import TASK, TASKS, effective_task, feature_available, feature_pause_key
from .ai_providers import (
    DEFAULT_MODEL, MAX_MODELS, ModelUnavailable, compatible_origins, default_model, discover_models, provider_for, providers_for,
    structured_output, validate_provider_key, validated_endpoint, validated_provider_values,
)
from .db import AIProvider, AITaskSetting, InstanceSecret, now
from .market_credentials import cipher, save_instance_secret
from .security import is_admin_session, lock_owned_profile, require_profile


class ProviderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["openai", "anthropic", "compatible"]
    endpoint: str | None = Field(default=None, max_length=500)
    models: list[str] = Field(default_factory=list, max_length=MAX_MODELS)
    api_key: str | None = Field(default=None, max_length=1024)


class ModelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=160)


class DefaultInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: str | None = Field(max_length=36)
    model: str | None = Field(max_length=160)


class TaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = Field(strict=True)
    use_default: bool = Field(default=False, strict=True)
    provider_id: str | None = Field(default=None, max_length=36)
    model: str | None = Field(default=None, max_length=160)
    consent: str | None = Field(default=None, max_length=64)


class FeatureInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    available: bool = Field(strict=True)


async def parse_payload(request, cls):
    error = "Enter valid AI settings."
    payload = await bounded_json(request, 180_000 if cls is ProviderInput else 10_240, "The AI settings payload is too long.", error)
    try:
        return cls.model_validate(payload)
    except ValidationError:
        raise HTTPException(422, error) from None


def provider_status(db, settings):
    return {
        "providers": [provider.public() for provider in providers_for(db, settings).values()],
        "compatibleOrigins": compatible_origins(settings),
    }


def model_options(db, settings):
    selected = default_model(db, settings)
    return {
        "defaultModel": {"providerId": selected[0].id, "model": selected[1]} if selected else None,
        "defaultUnavailable": not selected and db.get(InstanceSecret, DEFAULT_MODEL) is not None,
        "providers": [{"id": provider.id, "name": provider.name, "kind": provider.kind,
                       "endpoint": provider.base_url, "models": provider.models, "consent": provider.consent}
                      for provider in providers_for(db, settings).values() if provider.available],
    }


def feature_status(db, settings):
    features = [{"id": task, **metadata, "available": feature_available(db, task)}
                for task, metadata in TASKS.items()]
    return {**model_options(db, settings), "features": features}


def save_provider(db, settings, body, provider_id=None):
    row = db.get(AIProvider, provider_id, with_for_update=True) if provider_id else None
    previous = provider_for(db, settings, provider_id)
    if provider_id and not row and not previous:
        raise HTTPException(404, "AI provider not found.")
    kind = row.kind if row else previous.kind if previous else body.kind
    if kind != body.kind:
        raise HTTPException(422, "Add a new connection to change the provider type.")
    try:
        name = body.name.strip()
        if not name:
            raise ValueError("Enter a connection name.")
        endpoint = validated_endpoint(kind, body.endpoint, settings)
        old_key = previous.api_key if previous and previous.base_url == endpoint else None
        key = body.api_key.strip() if body.api_key is not None else old_key
        validate_provider_key(kind, endpoint, key)
        if body.models:
            _, models = validated_provider_values(kind, endpoint, [model.strip() for model in body.models], settings)
        else:
            models = discover_models(kind, endpoint, key, settings.ai_ca_bundle)
    except ModelUnavailable as error:
        raise HTTPException(502, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if not row:
        row = AIProvider(id=provider_id) if provider_id else AIProvider()
        db.add(row)
    row.name, row.kind, row.base_url, row.models = name, kind, endpoint, list(models)
    row.key_ciphertext = cipher(settings).encrypt(key.encode()).decode() if key else None
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(409, "The connection changed. Reload and try again.") from None
    return provider_status(db, settings)


def profile_status(db, settings, profile_id):
    tasks = []
    for id_, metadata in TASKS.items():
        pref = db.get(AITaskSetting, (profile_id, id_))
        available = feature_available(db, id_)
        tasks.append({
            "id": id_, **metadata, "available": available, "enabled": bool(pref and pref.enabled),
            "active": bool(effective_task(db, settings, pref) and (id_ != TASK or settings.broker_url)),
            "useDefault": not pref or (pref.provider_id is None and pref.model is None),
            "providerId": pref.provider_id if pref else None, "model": pref.model if pref else None,
            "error": pref.error if available and pref and pref.enabled else None,
        })
    return {**model_options(db, settings), "workerConfigured": bool(settings.broker_url), "tasks": tasks}


def mount_ai_routes(app, Database, ReadUser, WriteUser, settings):
    admin_path = "/api/admin/ai/providers"
    feature_path = "/api/admin/ai/features"
    profile_path = "/api/profiles/{profile_id}/ai"

    def require_admin(request, db, user):
        if not is_admin_session(request, db, user):
            raise HTTPException(403, "Sign in with a Daymark administrator account to continue.")

    @app.get(feature_path)
    def list_ai_features(request: Request, db: Database, user: ReadUser):
        require_admin(request, db, user)
        return feature_status(db, settings)

    @app.put("/api/admin/ai/default-model")
    def set_default_model(body: DefaultInput, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        saved = db.get(InstanceSecret, DEFAULT_MODEL, with_for_update=True)
        if body.provider_id is None and body.model is None:
            if saved:
                db.delete(saved)
        else:
            provider = provider_for(db, settings, body.provider_id)
            if not provider or body.model not in provider.models:
                raise HTTPException(422, "Choose an available provider and model.")
            save_instance_secret(db, settings, DEFAULT_MODEL, json.dumps({
                "providerId": provider.id, "model": body.model, "consent": provider.consent,
            }))
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, "Default model changed. Reload and try again.") from None
        return feature_status(db, settings)

    @app.put(feature_path + "/{task}")
    def set_ai_feature(task: str, body: FeatureInput, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        if task not in TASKS:
            raise HTTPException(404, "AI feature not found.")
        key = feature_pause_key(task)
        paused = db.get(InstanceSecret, key, with_for_update=True)
        if body.available and paused:
            db.delete(paused)
        elif not body.available and not paused:
            save_instance_secret(db, settings, key, "true")
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, "Feature availability changed. Reload and try again.") from None
        return feature_status(db, settings)

    @app.get(admin_path)
    def list_ai_providers(request: Request, db: Database, user: ReadUser):
        require_admin(request, db, user)
        return provider_status(db, settings)

    @app.post(admin_path, status_code=201)
    async def create_ai_provider(request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        return await run_in_threadpool(save_provider, db, settings, await parse_payload(request, ProviderInput))

    @app.put(admin_path + "/{provider_id}")
    async def update_ai_provider(provider_id: str, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        return await run_in_threadpool(save_provider, db, settings, await parse_payload(request, ProviderInput), provider_id)

    @app.post(admin_path + "/{provider_id}/refresh")
    def refresh_models(provider_id: str, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        row = db.get(AIProvider, provider_id, with_for_update=True)
        provider = provider_for(db, settings, provider_id)
        if not row or not provider:
            raise HTTPException(422, "Choose an available saved connection.")
        try:
            row.models = list(discover_models(provider.kind, provider.base_url, provider.api_key, settings.ai_ca_bundle))
        except ModelUnavailable as error:
            raise HTTPException(502, str(error)) from None
        db.commit()
        return provider_status(db, settings)

    @app.delete(admin_path + "/{provider_id}")
    def delete_ai_provider(provider_id: str, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        row = db.get(AIProvider, provider_id, with_for_update=True)
        if not row:
            raise HTTPException(404, "No saved connection to remove.")
        db.delete(row)
        db.commit()
        return provider_status(db, settings)

    @app.post(admin_path + "/{provider_id}/test", status_code=204)
    async def test_ai_provider(provider_id: str, request: Request, db: Database, user: WriteUser):
        require_admin(request, db, user)
        body = await parse_payload(request, ModelInput)
        provider = provider_for(db, settings, provider_id)
        if not provider or body.model not in provider.models:
            raise HTTPException(422, "Choose a model from an available connection.")
        schema = {"type": "object", "properties": {"category": {"type": "string", "enum": ["groceries"]}},
                  "required": ["category"], "additionalProperties": False}
        try:
            result = await run_in_threadpool(
                structured_output, provider, body.model, schema,
                "This is a synthetic connection test. Return groceries as the category.",
                {"description": "Fictional Corner Grocery", "direction": "debit"},
                ca_bundle=settings.ai_ca_bundle,
            )
            if result != {"category": "groceries"}:
                raise ModelUnavailable("The model did not return the required JSON format.")
        except ModelUnavailable as error:
            raise HTTPException(502, str(error)) from None

    @app.get(profile_path)
    def ai_task_settings(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return profile_status(db, settings, profile_id)

    @app.put(profile_path + "/{task}")
    def set_ai_task(profile_id: str, task: str, body: TaskInput, db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        if task not in TASKS:
            raise HTTPException(404, "AI task not found.")
        pref = db.get(AITaskSetting, (profile_id, task))
        if body.use_default:
            if body.model is not None or body.provider_id is not None:
                raise HTTPException(422, "Choose the global default or a specific model.")
            selected = default_model(db, settings)
            provider, model = selected or (None, None)
        else:
            provider, model = provider_for(db, settings, body.provider_id), body.model
        valid = provider and model in provider.models
        if body.enabled:
            if not feature_available(db, task):
                raise HTTPException(409, "An administrator has paused this feature.")
            if task == TASK and not settings.broker_url:
                raise HTTPException(409, "Configure the Daymark worker before enabling AI suggestions.")
            if not valid:
                raise HTTPException(422, "Choose an available provider and model.")
            if body.consent != provider.consent:
                raise HTTPException(422, "Confirm where this task sends your data.")
        if not pref:
            pref = AITaskSetting(profile_id=profile_id, task=task)
            db.add(pref)
        pref.enabled, pref.error, pref.next_run_at = body.enabled, None, now()
        pref.provider_id, pref.model = (body.provider_id, body.model) if valid else (None, None)
        pref.consent = provider.consent if body.enabled else None
        db.commit()
        return profile_status(db, settings, profile_id)
