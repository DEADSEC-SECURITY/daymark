"""Admin-managed provider settings with deployment environment defaults."""

import json

from pydantic import SecretStr

from .asset_prices import ASSET_KEY_FIELDS
from .db import InstanceSecret
from .market_credentials import read_instance_secret


PLAID_FIELDS = ("plaid_client_id", "plaid_secret")
BREVO_FIELDS = ("brevo_api_key", "brevo_sender_email")
SSO_SECRET = "oidc_client_secret"
TELLER_CONFIG = "teller_configuration"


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


def teller_settings(db, settings):
    record = read_instance_secret(db, settings, TELLER_CONFIG)
    if record is None:
        return settings
    return settings.model_copy(update={key: SecretStr(value) if value and key in {
        "teller_certificate", "teller_private_key", "teller_signing_key",
    } else value for key, value in json.loads(record).items()})


def integration_status(db, settings):
    from .bank_provider_clients import teller_configured

    teller = teller_settings(db, settings)
    return {
        "assetPrices": {provider: value_source(db, settings, field) for provider, field in ASSET_KEY_FIELDS.items()},
        "plaid": {"environment": settings.plaid_environment,
                  "clientIdSource": value_source(db, settings, "plaid_client_id"),
                  "secretSource": value_source(db, settings, "plaid_secret")},
        "teller": {"environment": teller.teller_environment, "applicationId": teller.teller_application_id,
                   "source": "daymark" if db.get(InstanceSecret, TELLER_CONFIG) else "server" if teller_configured(teller) else None},
        "email": {"keySource": value_source(db, settings, "brevo_api_key"),
                  "senderEmail": provider_value(db, settings, "brevo_sender_email"),
                  "senderSource": value_source(db, settings, "brevo_sender_email"),
                  "workerConfigured": bool(settings.broker_url)},
        "sso": {"secretSource": "server" if settings.sso_environment_only else value_source(db, settings, SSO_SECRET),
                "environmentOnly": settings.sso_environment_only},
    }
