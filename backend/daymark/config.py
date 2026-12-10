from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PLAID_COUNTRIES = frozenset("US CA GB ES NL FR IE DE IT PL DK NO SE EE LT LV PT BE AT FI".split())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DAYMARK_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://daymark@127.0.0.1:5432/daymark"
    origin: str = "http://127.0.0.1:4200"
    public_origin: str | None = None
    session_secret: SecretStr
    encryption_key: SecretStr
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: SecretStr
    plaid_environment: Literal["sandbox", "production"] = "sandbox"
    plaid_client_id: SecretStr | None = None
    plaid_secret: SecretStr | None = None
    plaid_country_codes: tuple[str, ...] = ("US", "CA")
    plaid_webhooks: bool = False
    plaid_liabilities: bool = False
    broker_url: SecretStr | None = None
    brevo_api_key: SecretStr | None = None
    brevo_sender_email: str | None = None
    push_private_key: SecretStr | None = None
    push_contact_email: str | None = None
    finnhub_api_key: SecretStr | None = None
    receipt_s3_endpoint: str | None = None
    receipt_s3_bucket: str | None = None
    receipt_s3_access_key: SecretStr | None = None
    receipt_s3_secret_key: SecretStr | None = None
    receipt_s3_ca_bundle: str | None = None

    @model_validator(mode="after")
    def validate_endpoints(self):
        origin = urlsplit(self.origin)
        issuer = urlsplit(self.oidc_issuer)
        if origin.path or origin.query or origin.fragment or origin.username or not origin.hostname:
            raise ValueError("DAYMARK_ORIGIN must be an origin without a trailing slash")
        if origin.scheme != "https" and not (origin.scheme == "http" and origin.hostname in {"localhost", "127.0.0.1"}):
            raise ValueError("DAYMARK_ORIGIN needs HTTPS outside loopback")
        if self.public_origin:
            public = urlsplit(self.public_origin)
            if (origin.scheme != "https" or public.scheme != "https" or not public.hostname
                    or public.path or public.query or public.fragment or public.username is not None
                    or public.hostname == origin.hostname):
                raise ValueError("DAYMARK_PUBLIC_ORIGIN must be a separate HTTPS origin without a trailing slash")
        if not self.plaid_country_codes or set(self.plaid_country_codes) - PLAID_COUNTRIES:
            raise ValueError("DAYMARK_PLAID_COUNTRY_CODES must contain supported Plaid country codes")
        if self.plaid_webhooks and not (self.public_origin or self.origin).startswith("https://"):
            raise ValueError("Plaid webhooks need a public HTTPS origin")
        if bool(self.push_private_key) != bool(self.push_contact_email):
            raise ValueError("Set both DAYMARK_PUSH_PRIVATE_KEY and DAYMARK_PUSH_CONTACT_EMAIL to enable push notifications")
        if issuer.scheme != "https" and not (issuer.scheme == "http" and issuer.hostname in {"localhost", "127.0.0.1"}):
            raise ValueError("The OIDC issuer needs HTTPS outside loopback")
        if issuer.username or issuer.query or issuer.fragment:
            raise ValueError("The OIDC issuer cannot include credentials, query parameters, or fragments")
        if len(self.session_secret.get_secret_value()) < 32:
            raise ValueError("Use at least 32 random characters for DAYMARK_SESSION_SECRET")
        storage = (self.receipt_s3_endpoint, self.receipt_s3_bucket,
                   self.receipt_s3_access_key, self.receipt_s3_secret_key)
        if any(item is not None for item in (*storage, self.receipt_s3_ca_bundle)):
            if not all(storage):
                raise ValueError("Set the receipt S3 endpoint, bucket, access key, and secret key together")
            endpoint = urlsplit(self.receipt_s3_endpoint)
            local_http = endpoint.scheme == "http" and endpoint.hostname in {"localhost", "127.0.0.1", "::1"}
            if (not endpoint.hostname or endpoint.username is not None or endpoint.path not in {"", "/"}
                    or endpoint.query or endpoint.fragment or (endpoint.scheme != "https" and not local_http)):
                raise ValueError("The receipt S3 endpoint must be an HTTPS origin or use loopback HTTP")
        return self

    @property
    def secure_cookie(self):
        return self.origin.startswith("https://")

    @property
    def notification_email_available(self):
        return bool(self.broker_url and self.brevo_api_key and self.brevo_sender_email)

    @property
    def plaid_webhook_url(self):
        return (self.public_origin or self.origin) + "/api/webhooks/plaid" if self.plaid_webhooks else None

    def request_origin(self, host: str) -> str:
        if self.public_origin and host.lower() == urlsplit(self.public_origin).netloc.lower():
            return self.public_origin
        return self.origin


@lru_cache
def get_settings() -> Settings:
    return Settings()
