from functools import lru_cache
from ipaddress import ip_address
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PLAID_COUNTRIES = frozenset("US CA GB ES NL FR IE DE IT PL DK NO SE EE LT LV PT BE AT FI".split())
SMTP_SECURITY = ("starttls", "tls", "none")
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def smtp_problem(host, port, security, username, password, sender):
    """Return why an SMTP configuration is unusable, or None. Shared by the environment and the Admin page."""
    if bool(host) != bool(sender):
        return "Set the SMTP host and sender address together."
    if bool(username) != bool(password):
        return "Set the SMTP username and password together."
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        return "The SMTP port must be between 1 and 65535."
    if security not in SMTP_SECURITY:
        return "Choose STARTTLS, TLS, or no encryption for SMTP."
    if host:
        try:
            ip_address(host)
        except ValueError:
            if len(host) > 253 or not re.fullmatch(r"[A-Za-z0-9_](?:[A-Za-z0-9_.-]*[A-Za-z0-9_])?", host):
                return "Enter a valid SMTP host."
        if len(sender) > 320 or not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+", sender):
            return "Enter a valid sender email address."
        if security == "none" and host.lower() not in LOOPBACK_HOSTS:
            return "SMTP without encryption is only allowed for a loopback host."
    for value, limit in ((username, 320), (password, 1024)):
        if value and (len(value) > limit or any(ord(character) < 32 or ord(character) == 127 for character in value)):
            return "Enter a valid SMTP username and password."
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DAYMARK_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://daymark@127.0.0.1:5432/daymark"
    origin: str = "http://127.0.0.1:4200"
    public_origin: str | None = None
    session_secret: SecretStr
    encryption_key: SecretStr
    local_auth: bool | None = None
    oidc_issuer: str | None = None
    oidc_recovery_path: str | None = None
    oidc_email_verification_path: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    sso_environment_only: bool = False
    plaid_environment: Literal["sandbox", "production"] = "sandbox"
    plaid_client_id: SecretStr | None = None
    plaid_secret: SecretStr | None = None
    plaid_country_codes: tuple[str, ...] = ("US", "CA")
    plaid_webhooks: bool = False
    plaid_liabilities: bool = False
    broker_url: SecretStr | None = None
    brevo_api_key: SecretStr | None = None
    brevo_sender_email: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_sender_email: str | None = None
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    smtp_ca_bundle: str | None = None
    push_private_key: SecretStr | None = None
    push_contact_email: str | None = None
    finnhub_api_key: SecretStr | None = None
    brave_search_api_key: SecretStr | None = None
    ai_openai_api_key: SecretStr | None = None
    ai_openai_models: tuple[str, ...] = ()
    ai_anthropic_api_key: SecretStr | None = None
    ai_anthropic_models: tuple[str, ...] = ()
    ai_compatible_base_url: str | None = None
    ai_compatible_api_key: SecretStr | None = None
    ai_compatible_models: tuple[str, ...] = ()
    ai_compatible_origins: tuple[str, ...] = ()
    ai_ca_bundle: str | None = None
    carapi_api_key: SecretStr | None = None
    coingecko_api_key: SecretStr | None = None
    marketcheck_api_key: SecretStr | None = None
    rentcast_api_key: SecretStr | None = None
    watchcharts_api_key: SecretStr | None = None
    pricecharting_api_key: SecretStr | None = None
    vehicle_vin_lookup: bool = True
    vehicle_plate_lookup: bool = False
    vehicle_estimates: bool = True
    receipt_s3_endpoint: str | None = None
    receipt_s3_bucket: str | None = None
    receipt_s3_access_key: SecretStr | None = None
    receipt_s3_secret_key: SecretStr | None = None
    receipt_s3_ca_bundle: str | None = None

    @model_validator(mode="after")
    def validate_endpoints(self):
        origin = urlsplit(self.origin)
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
        smtp = smtp_problem(self.smtp_host, self.smtp_port, self.smtp_security, self.smtp_username,
                            self.smtp_password.get_secret_value() if self.smtp_password else None,
                            self.smtp_sender_email)
        if smtp:
            raise ValueError("DAYMARK_SMTP_* settings: " + smtp)
        oidc = (self.oidc_issuer, self.oidc_client_id,
                self.oidc_client_secret.get_secret_value() if self.oidc_client_secret else None)
        if any(oidc) or self.oidc_recovery_path or self.oidc_email_verification_path or self.sso_environment_only:
            if not all(value and value.strip() for value in oidc):
                raise ValueError("Set the OIDC issuer, client ID and client secret together")
            issuer = urlsplit(self.oidc_issuer)
            if issuer.scheme != "https" and not (issuer.scheme == "http" and issuer.hostname in {"localhost", "127.0.0.1"}):
                raise ValueError("The OIDC issuer needs HTTPS outside loopback")
            if issuer.username is not None or issuer.query or issuer.fragment or not issuer.hostname:
                raise ValueError("The OIDC issuer cannot include credentials, query parameters, or fragments")
        elif not self.local_enabled:
            raise ValueError("Enable local sign-in or configure OIDC")
        for path in (self.oidc_recovery_path, self.oidc_email_verification_path):
            if path and not re.fullmatch(r"/if/flow/[a-z0-9-]+/", path):
                raise ValueError("OIDC recovery and email verification paths must point to Authentik flows")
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
    def local_enabled(self):
        # Keep existing OIDC deployments SSO-only unless the operator opts in.
        return self.local_auth if self.local_auth is not None else not self.oidc_issuer

    @property
    def secure_cookie(self):
        return self.origin.startswith("https://")

    def oidc_flow_url(self, path):
        if not path:
            return None
        issuer = urlsplit(self.oidc_issuer)
        return f"{issuer.scheme}://{issuer.netloc}{path}"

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
