from functools import lru_cache
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_SKIP_ISSUER_ENVS = {"test", "testing", "staging", "stage", "dev", "development"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Runtime Environment
    APP_ENV: str = "production"

    # Server & Outbound TLS Policy
    TLS_ENABLED: bool = True
    TLS_CERT_FILE: str = "/etc/phedron/certs/tls.crt"
    TLS_KEY_FILE: str = "/etc/phedron/certs/tls.key"
    TLS_CA_FILE: str = ""
    TLS_EXTRA_CA_BUNDLE: str = ""
    TLS_ALLOW_TLS12: bool = False
    TLS_SKIP_ISSUER_VALIDATION: bool = False
    TLS_RELOAD_INTERVAL_SECONDS: float = 5.0
    BACKEND_HOST: str = "0.0.0.0"
    BACKEND_PORT: int = 8443

    # Internal gRPC PostgreSQL Gateway
    DB_GRPC_TARGET: str = "db-grpc:50051"
    DB_GRPC_TLS_ENABLED: bool = False
    DB_GRPC_TLS_CA_FILE: str = ""
    DB_GRPC_TIMEOUT_SECONDS: float = 10.0

    # Keycloak OIDC & OAuth2 Authorization
    KEYCLOAK_URL: str
    KEYCLOAK_REALM: str
    KEYCLOAK_CLIENT_ID: str
    KEYCLOAK_AUDIENCE: str = ""
    ORDER_MANAGER_RESOURCE_ID: str = "order-manager"
    ORDER_MANAGER_ROLE: str = "operator"

    # External OMS Gateway (HOST REST Client API v9)
    OMS_API_BASE_URL: str
    OMS_OAUTH_TOKEN_URL: str
    OMS_CLIENT_ID: str
    OMS_CLIENT_SECRET: str
    OMS_OAUTH_SCOPE: str = "openid email profile"

    # OMS Domain & CloudEvents Headers
    OMS_CLIENT_NO: str = "CLIENT_01"
    OMS_BUSINESS_CASE_NO: str = "STANDARD_DELIVERY"
    OMS_CE_SOURCE: str = "urn:phedron:order-simulator"
    OMS_CE_KNAPP_ACCOUNT: str
    OMS_CE_KNAPP_STAGE: str = "QA"
    OMS_CE_KNAPP_INSTANCE: str = ""
    OMS_REQUEST_TIMEOUT_SECONDS: float = 30.0

    # JSON Region & Business Profile Configs
    REGION_PROFILES_FILE: str = "/etc/phedron/config/regions"
    REGION_PROFILES_DIR: str = ""
    BUSINESS_PROFILES_FILE: str = "/etc/phedron/config/business-profiles.json"

    # Scheduler
    SCHEDULER_ENABLED: bool = False
    SCHEDULER_INTERVAL_SECONDS: int = 300
    SCHEDULER_AREA_PROFILE_ID: int = 1
    SCHEDULER_BUSINESS_PROFILE_CODE: str = "food"
    SCHEDULER_CONCURRENCY: int = 5

    # HTTP / CORS
    CORS_ORIGINS: str = "https://localhost:8080,http://localhost:8080"

    @field_validator("OMS_API_BASE_URL", "KEYCLOAK_URL", mode="before")
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/") if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_tls_policy(self) -> "Settings":
        env_normalized = self.APP_ENV.strip().lower()
        if self.TLS_SKIP_ISSUER_VALIDATION and env_normalized not in ALLOWED_SKIP_ISSUER_ENVS:
            raise ValueError(
                "TLS_SKIP_ISSUER_VALIDATION=true is only permitted in test/staging environments "
                f"(received APP_ENV={self.APP_ENV!r})."
            )
        return self

    @property
    def is_test_or_staging(self) -> bool:
        return self.APP_ENV.strip().lower() in ALLOWED_SKIP_ISSUER_ENVS

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def keycloak_issuer(self) -> str:
        return f"{self.KEYCLOAK_URL}/realms/{self.KEYCLOAK_REALM}"

    @property
    def keycloak_jwks_url(self) -> str:
        return f"{self.keycloak_issuer}/protocol/openid-connect/certs"

    @property
    def keycloak_userinfo_url(self) -> str:
        return f"{self.keycloak_issuer}/protocol/openid-connect/userinfo"

    @property
    def knapp_instances(self) -> list[str]:
        if not self.OMS_CE_KNAPP_INSTANCE.strip():
            return []
        return [item.strip() for item in self.OMS_CE_KNAPP_INSTANCE.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
