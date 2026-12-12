"""Admin-managed provider settings with deployment environment defaults."""

from .asset_prices import ASSET_KEY_FIELDS
from .db import InstanceSecret
from .market_credentials import read_instance_secret


PLAID_FIELDS = ("plaid_client_id", "plaid_secret")
BREVO_FIELDS = ("brevo_api_key", "brevo_sender_email")
SSO_SECRET = "oidc_client_secret"


def server_value(settings, key):
    value = getattr(settings, key)
    return value.get_secret_value() if hasattr(value, "get_secret_value") else value


def provider_value(db, settings, key):
    stored = read_instance_secret(db, settings, key)
    return stored if stored is not None else server_value(settings, key)


def value_source(db, settings, key):
    if db.get(InstanceSecret, key) is not None:
        return "daymark"
    return "server" if server_value(settings, key) else None


def brevo_settings(db, settings):
    return tuple(provider_value(db, settings, key) for key in BREVO_FIELDS)


def asset_price_keys(db, settings):
    return {provider: provider_value(db, settings, field) for provider, field in ASSET_KEY_FIELDS.items()}


def integration_status(db, settings):
    return {
        "braveSource": value_source(db, settings, "brave_search_api_key"),
        "assetPrices": {provider: value_source(db, settings, field) for provider, field in ASSET_KEY_FIELDS.items()},
        "plaid": {"environment": settings.plaid_environment,
                  "clientIdSource": value_source(db, settings, "plaid_client_id"),
                  "secretSource": value_source(db, settings, "plaid_secret")},
        "email": {"keySource": value_source(db, settings, "brevo_api_key"),
                  "senderEmail": provider_value(db, settings, "brevo_sender_email"),
                  "senderSource": value_source(db, settings, "brevo_sender_email"),
                  "workerConfigured": bool(settings.broker_url)},
        "sso": {"secretSource": "server" if settings.sso_environment_only else value_source(db, settings, SSO_SECRET),
                "environmentOnly": settings.sso_environment_only},
    }
