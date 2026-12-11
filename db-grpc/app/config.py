from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "production"

    # PostgreSQL Connection Pool
    POSTGRES_DSN: str
    POSTGRES_POOL_MIN_SIZE: int = 5
    POSTGRES_POOL_MAX_SIZE: int = 30

    # gRPC Server Listener
    DB_GRPC_HOST: str = "0.0.0.0"
    DB_GRPC_PORT: int = 50051
    DB_GRPC_TLS_ENABLED: bool = False
    DB_GRPC_TLS_CERT_FILE: str = "/etc/phedron/certs/tls.crt"
    DB_GRPC_TLS_KEY_FILE: str = "/etc/phedron/certs/tls.key"
    DB_GRPC_TLS_CA_FILE: str = ""

    # JSON Region & Business Profile Configs
    REGION_PROFILES_FILE: str = "/etc/phedron/config/regions"
    REGION_PROFILES_DIR: str = ""
    BUSINESS_PROFILES_FILE: str = "/etc/phedron/config/business-profiles.json"

    @property
    def asyncpg_dsn(self) -> str:
        # Accept either postgresql+asyncpg:// or postgresql://
        if self.POSTGRES_DSN.startswith("postgresql+asyncpg://"):
            return "postgresql://" + self.POSTGRES_DSN[len("postgresql+asyncpg://") :]
        return self.POSTGRES_DSN


@lru_cache
def get_settings() -> Settings:
    return Settings()
