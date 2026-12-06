from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DAYMARK_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://daymark@127.0.0.1:5432/daymark"
    origin: str = "http://127.0.0.1:4200"
    session_secret: SecretStr
    encryption_key: SecretStr
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: SecretStr
    plaid_environment: Literal["sandbox", "production"] = "sandbox"
    plaid_client_id: SecretStr | None = None
    plaid_secret: SecretStr | None = None
    broker_url: SecretStr | None = None

    @model_validator(mode="after")
    def validate_endpoints(self):
        origin = urlsplit(self.origin)
        issuer = urlsplit(self.oidc_issuer)
        if origin.path or origin.query or origin.fragment or origin.username or not origin.hostname:
            raise ValueError("DAYMARK_ORIGIN must be an origin without a trailing slash")
        if origin.scheme != "https" and not (origin.scheme == "http" and origin.hostname in {"localhost", "127.0.0.1"}):
            raise ValueError("DAYMARK_ORIGIN needs HTTPS outside loopback")
        if issuer.scheme != "https" and not (issuer.scheme == "http" and issuer.hostname in {"localhost", "127.0.0.1"}):
            raise ValueError("The OIDC issuer needs HTTPS outside loopback")
        if issuer.username or issuer.query or issuer.fragment:
            raise ValueError("The OIDC issuer cannot include credentials, query parameters, or fragments")
        if len(self.session_secret.get_secret_value()) < 32:
            raise ValueError("Use at least 32 random characters for DAYMARK_SESSION_SECRET")
        return self

    @property
    def secure_cookie(self):
        return self.origin.startswith("https://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
