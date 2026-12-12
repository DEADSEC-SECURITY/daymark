"""Server-side credentials and structured responses from configured model providers."""

from dataclasses import dataclass, field
from hashlib import sha256
from ipaddress import ip_address
import json
import re
import ssl
from time import monotonic
from urllib.parse import urlsplit

from cryptography.fernet import InvalidToken
import httpx
from sqlalchemy import select

from .db import AIProvider
from .market_credentials import cipher, read_instance_secret
from .runtime_integrations import server_value


CLOUD_URLS = {"openai": "https://api.openai.com/v1", "anthropic": "https://api.anthropic.com/v1"}
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\-]{0,159}")
MAX_MODELS = 1024
DEFAULT_MODEL = "ai_default_model"
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class ModelUnavailable(Exception):
    """A configured model did not provide a usable response."""


def endpoint(value):
    if not isinstance(value, str) or len(value) > 500 or any(char.isspace() for char in value):
        raise ValueError("Enter a valid model endpoint.")
    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise ValueError("Enter a valid model endpoint hostname and port.") from None
    if (parts.scheme not in {"http", "https"} or not host or parts.username is not None
            or parts.query or parts.fragment or port == 0):
        raise ValueError("Use an HTTP or HTTPS endpoint without credentials, queries, or fragments.")
    try:
        ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", host):
            raise ValueError("Enter a valid model endpoint hostname.") from None
    path = parts.path.rstrip("/")
    if path and (not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)+", path) or set(path.split("/")) & {".", ".."}):
        raise ValueError("Enter a valid model endpoint path.")
    authority = f"[{host}]" if ":" in host else host
    if port is not None and port != {"http": 80, "https": 443}[parts.scheme]:
        authority += f":{port}"
    origin = f"{parts.scheme}://{authority}"
    return origin, origin + path


def compatible_origins(settings):
    values = (*settings.ai_compatible_origins, *([settings.ai_compatible_base_url]
                                                if settings.ai_compatible_base_url else []))
    origins = set()
    for value in values:
        try:
            origins.add(endpoint(value)[0])
        except ValueError:
            continue
    return sorted(origins)


def validated_endpoint(kind, base_url, settings):
    if kind in CLOUD_URLS:
        return CLOUD_URLS[kind]
    if kind != "compatible":
        raise ValueError("Choose a supported AI provider.")
    origin, base = endpoint(base_url)
    if origin not in compatible_origins(settings):
        raise ValueError("Add this endpoint origin to DAYMARK_AI_COMPATIBLE_ORIGINS on the server.")
    return base


def validated_provider_values(kind, base_url, models, settings):
    model_ids = tuple(dict.fromkeys(models))
    if not model_ids or len(model_ids) > MAX_MODELS or any(not MODEL_ID.fullmatch(model) for model in model_ids):
        raise ValueError(f"Enter 1 to {MAX_MODELS} valid model IDs.")
    return validated_endpoint(kind, base_url, settings), model_ids


def validate_provider_key(kind, base_url, api_key):
    if kind in CLOUD_URLS and not api_key:
        raise ValueError("Enter the provider API key.")
    if api_key and not re.fullmatch(r"[\x21-\x7e]{1,1024}", api_key):
        raise ValueError("Enter a valid API key.")
    parts = urlsplit(base_url)
    if api_key and parts.scheme != "https" and parts.hostname not in LOOPBACK:
        raise ValueError("Use HTTPS to send an API key to this endpoint.")


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    kind: str
    base_url: str
    models: tuple[str, ...]
    api_key: str | None = field(repr=False)
    source: str = "daymark"
    available: bool = True

    @property
    def consent(self):
        return sha256(f"{self.id}\n{self.kind}\n{self.base_url}".encode()).hexdigest()

    def public(self):
        return {"id": self.id, "name": self.name, "kind": self.kind, "endpoint": self.base_url,
                "models": self.models, "hasKey": bool(self.api_key), "source": self.source, "available": self.available}


def environment_providers(settings):
    defaults = {"openai": "OpenAI", "anthropic": "Anthropic Claude", "compatible": "Compatible endpoint"}
    providers = {}
    for kind, name in defaults.items():
        key = server_value(settings, f"ai_{kind}_api_key")
        models = getattr(settings, f"ai_{kind}_models")
        if not models:
            continue
        try:
            base, model_ids = validated_provider_values(kind, settings.ai_compatible_base_url, models, settings)
            validate_provider_key(kind, base, key)
        except ValueError:
            continue
        providers[kind] = Provider(kind, name, kind, base, model_ids, key, "server")
    return providers


def provider_from_row(row, settings):
    base, models = validated_provider_values(row.kind, row.base_url, row.models, settings)
    key = cipher(settings).decrypt(row.key_ciphertext.encode()).decode() if row.key_ciphertext else None
    validate_provider_key(row.kind, base, key)
    return Provider(row.id, row.name, row.kind, base, models, key)


def provider_for(db, settings, provider_id):
    if not provider_id:
        return None
    row = db.get(AIProvider, provider_id)
    if row:
        try:
            return provider_from_row(row, settings)
        except (ValueError, InvalidToken):
            return None
    return environment_providers(settings).get(provider_id)


def providers_for(db, settings):
    providers = environment_providers(settings)
    for row in db.scalars(select(AIProvider).order_by(AIProvider.name, AIProvider.id)):
        try:
            providers[row.id] = provider_from_row(row, settings)
        except (ValueError, InvalidToken):
            # Keep unavailable endpoints visible to Admin so they can be corrected or removed.
            providers[row.id] = Provider(row.id, row.name, row.kind, row.base_url, tuple(row.models), None, available=False)
    return providers


def default_model(db, settings):
    try:
        saved = read_instance_secret(db, settings, DEFAULT_MODEL)
    except InvalidToken:
        return None
    if not saved:
        return None
    selection = json.loads(saved)
    provider = provider_for(db, settings, selection["providerId"])
    if provider and selection["model"] in provider.models and selection["consent"] == provider.consent:
        return provider, selection["model"]
    return None


def provider_headers(kind, key):
    if kind == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {key}"} if key else {}


def provider_client(ca_bundle):
    context = ssl.create_default_context()
    if ca_bundle:
        context.load_verify_locations(cafile=ca_bundle)
    return httpx.Client(timeout=httpx.Timeout(20, connect=5), follow_redirects=False, trust_env=False, verify=context)


def discover_models(kind, base, key, ca_bundle):
    """Read the provider catalog only after validating the destination and credential."""
    found = set()
    params = {"limit": 100} if kind == "anthropic" else {}
    deadline = monotonic() + 25
    try:
        with provider_client(ca_bundle) as client:
            for _ in range(12):
                with client.stream("GET", base + "/models", headers=provider_headers(kind, key), params=params) as response:
                    if response.status_code in {401, 403}:
                        raise ModelUnavailable("Check the API key and its permission to list models.")
                    if response.status_code == 429:
                        raise ModelUnavailable("The provider is rate limiting requests. Try again later.")
                    response.raise_for_status()
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        if len(raw) + len(chunk) > 2_000_000 or monotonic() > deadline:
                            raise ValueError()
                        raw.extend(chunk)
                page = json.loads(raw)
                for item in page["data"]:
                    model = item.get("id")
                    if not isinstance(model, str) or not MODEL_ID.fullmatch(model) or (key and len(key) >= 8 and key in model):
                        continue
                    if kind == "openai" and re.search(
                        r"(^|[-:])(embedding|moderation|tts|whisper|dall-e|image|transcribe|realtime|audio|sora)(-|$)", model
                    ):
                        continue
                    if kind == "anthropic":
                        capabilities = item.get("capabilities") or {}
                        if (capabilities.get("structured_outputs") or {}).get("supported") is False:
                            continue
                    found.add(model)
                if not page.get("has_more"):
                    break
                cursor = page["last_id"]
                if kind != "anthropic" or not MODEL_ID.fullmatch(cursor) or cursor == params.get("after_id"):
                    raise ValueError()
                params["after_id"] = cursor
            else:
                raise ValueError()
    except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise ModelUnavailable("Could not load models. Check the provider endpoint or enter model IDs manually.") from None
    if not found:
        raise ModelUnavailable("No usable models returned. Check your access or enter model IDs manually.")
    if len(found) > MAX_MODELS:
        raise ModelUnavailable("The provider returned too many models. Enter a shorter list manually.")
    return tuple(sorted(found, key=str.casefold))


def structured_output(provider, model, schema, instruction, data, *, ca_bundle=None, max_tokens=512):
    """Request validated JSON without sending provider errors or responses to logs."""
    if model not in provider.models:
        raise ModelUnavailable("This model is no longer configured.")
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    user_message = {"role": "user", "content": content}
    headers = provider_headers(provider.kind, provider.api_key)
    if provider.kind == "anthropic":
        path = "/messages"
        payload = {"system": instruction, "messages": [user_message], "max_tokens": max_tokens,
                   "output_config": {"format": {"type": "json_schema", "schema": schema}}}
    else:
        path = "/chat/completions"
        limit = "max_completion_tokens" if provider.kind == "openai" else "max_tokens"
        payload = {"messages": [{"role": "system", "content": instruction}, user_message], limit: max_tokens,
                   "response_format": {"type": "json_schema",
                                       "json_schema": {"name": "daymark_result", "strict": True, "schema": schema}}}
    try:
        deadline = monotonic() + 25
        with provider_client(ca_bundle) as client, client.stream(
            "POST", provider.base_url + path, headers=headers, json={"model": model, **payload},
        ) as response:
            if response.status_code == 429:
                raise ModelUnavailable("The model provider is rate limiting requests.")
            response.raise_for_status()
            raw = bytearray()
            for chunk in response.iter_bytes():
                if len(raw) + len(chunk) > 128 * 1024 or monotonic() > deadline:
                    raise ValueError("AI response exceeded its limit")
                raw.extend(chunk)
        result = json.loads(raw)
        if provider.kind == "anthropic":
            if result["stop_reason"] != "end_turn":
                raise ValueError("Incomplete model response")
            answer = "".join(block["text"] for block in result["content"] if block["type"] == "text")
        else:
            choice = result["choices"][0]
            if choice["finish_reason"] != "stop" or choice["message"].get("refusal"):
                raise ValueError("Incomplete model response")
            answer = choice["message"]["content"]
        parsed = json.loads(answer)
        if not isinstance(parsed, dict):
            raise ValueError("Expected a JSON object")
        return parsed
    except (httpx.HTTPError, OSError, ValueError, TypeError, AttributeError, IndexError, KeyError):
        raise ModelUnavailable("Could not get a structured response. Check the endpoint, model, and credentials.") from None
