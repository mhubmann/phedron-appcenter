from functools import lru_cache
from pathlib import Path
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def resolve_secret_value(
    *,
    name: str,
    current_value: str,
    file_path: str = "",
    secrets_dir: str = "/run/secrets",
) -> str:
    if current_value and current_value.strip():
        return current_value

    explicit_file = file_path.strip()
    if explicit_file:
        candidate = Path(explicit_file)
        try:
            if candidate.is_file():
                secret_text = candidate.read_text(encoding="utf-8").rstrip("\r\n")
                if secret_text.strip():
                    return secret_text
        except OSError as exc:
            raise ValueError(f"{name}_FILE='{explicit_file}' could not be read: {exc}") from exc
        raise ValueError(f"{name}_FILE='{explicit_file}' does not exist or is empty.")

    secret_filenames = (name, name.lower(), name.lower().replace("_", "-"))
    search_dirs: list[Path] = []
    if secrets_dir and secrets_dir.strip():
        search_dirs.append(Path(secrets_dir.strip()))
    for fallback_dir in (Path("/run/secrets"), Path("/var/run/secrets")):
        if fallback_dir not in search_dirs:
            search_dirs.append(fallback_dir)

    checked_paths: list[str] = []
    for directory in search_dirs:
        for filename in secret_filenames:
            candidate = directory / filename
            checked_paths.append(str(candidate))
            try:
                if candidate.is_file():
                    secret_text = candidate.read_text(encoding="utf-8").rstrip("\r\n")
                    if secret_text.strip():
                        return secret_text
            except OSError:
                continue

    raise ValueError(
        f"{name} is empty and no secret was found in {name}_FILE or container secrets store "
        f"({', '.join(checked_paths[:4])}). Provide {name} in .env or mount a Podman/Kubernetes secret."
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "production"
    SECRETS_DIR: str = "/run/secrets"

    # PostgreSQL Connection Pool
    POSTGRES_DSN: str = Field(default="", repr=False)
    POSTGRES_DSN_FILE: str = ""
    POSTGRES_POOL_MIN_SIZE: int = 5
    POSTGRES_POOL_MAX_SIZE: int = 30

    # gRPC Server Listener
    DB_GRPC_HOST: str = "0.0.0.0"
    DB_GRPC_PORT: int = 50051
    DB_GRPC_TLS_ENABLED: bool = False
    DB_GRPC_TLS_CERT_FILE: str = "/etc/phedron/certs/tls.crt"
    DB_GRPC_TLS_KEY_FILE: str = "/etc/phedron/certs/tls.key"
    DB_GRPC_TLS_CA_FILE: str = ""

    # JSON Region, Business Profile & Article Ingest Paths
    REGION_PROFILES_DIR: str = "/etc/phedron/config/regions"
    BUSINESS_PROFILES_DIR: str = "/etc/phedron/config/businesses"
    ARTICLES_INGEST_FILE: str = "/etc/phedron/config/articles/articles.json"

    @model_validator(mode="after")
    def resolve_secrets(self) -> "Settings":
        self.POSTGRES_DSN = resolve_secret_value(
            name="POSTGRES_DSN",
            current_value=self.POSTGRES_DSN,
            file_path=self.POSTGRES_DSN_FILE,
            secrets_dir=self.SECRETS_DIR,
        )
        return self

    @property
    def asyncpg_dsn(self) -> str:
        # Accept either postgresql+asyncpg:// or postgresql://
        if self.POSTGRES_DSN.startswith("postgresql+asyncpg://"):
            return "postgresql://" + self.POSTGRES_DSN[len("postgresql+asyncpg://") :]
        return self.POSTGRES_DSN


@lru_cache
def get_settings() -> Settings:
    return Settings()
