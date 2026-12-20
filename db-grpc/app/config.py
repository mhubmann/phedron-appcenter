import json
import re
from functools import lru_cache
from pathlib import Path
from pydantic import Field, PrivateAttr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_HTTP_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")


def _read_secret_or_config_file(
    *,
    name: str,
    current_value: str,
    file_path: str = "",
    secrets_dir: str = "/run/secrets",
    required: bool = True,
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

    if not required:
        return ""

    raise ValueError(
        f"{name} is empty and no secret was found in {name}_FILE or container secrets store "
        f"({', '.join(checked_paths[:4])}). Provide {name} in .env or mount a Podman/Kubernetes secret."
    )


def resolve_secret_value(
    *,
    name: str,
    current_value: str,
    file_path: str = "",
    secrets_dir: str = "/run/secrets",
) -> str:
    return _read_secret_or_config_file(
        name=name,
        current_value=current_value,
        file_path=file_path,
        secrets_dir=secrets_dir,
        required=True,
    )


def parse_otel_headers(raw_headers: str) -> dict[str, str]:
    """Parse OTLP exporter headers from JSON object or key=value/key:value pairs."""
    text = raw_headers.strip()
    if not text:
        return {}

    if text.startswith("{"):
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"OTEL_EXPORTER_OTLP_HEADERS contains invalid JSON: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError("OTEL_EXPORTER_OTLP_HEADERS JSON must be an object.")
        entries = list(loaded.items())
    else:
        entries = []
        for chunk in re.split(r"[;\r\n]+", text):
            item = chunk.strip()
            if not item:
                continue
            eq_idx = item.find("=")
            colon_idx = item.find(":")
            if eq_idx != -1 and (colon_idx == -1 or eq_idx < colon_idx):
                k, v = item[:eq_idx], item[eq_idx + 1 :]
            elif colon_idx != -1:
                k, v = item[:colon_idx], item[colon_idx + 1 :]
            else:
                raise ValueError(
                    f"Invalid OTEL_EXPORTER_OTLP_HEADERS entry {item!r}. Expected JSON object or 'Header=Value' pairs."
                )
            entries.append((k, v))

    parsed: dict[str, str] = {}
    seen_lower: dict[str, str] = {}
    for raw_key, raw_val in entries:
        if not isinstance(raw_key, str):
            raise ValueError("OTEL_EXPORTER_OTLP_HEADERS keys must be strings.")
        header_name = raw_key.strip()
        if not header_name or not _HTTP_HEADER_NAME_RE.match(header_name):
            raise ValueError(f"Invalid OTEL header name {raw_key!r}.")
        if header_name.lower() in {"content-length", "host"}:
            raise ValueError(f"OTEL header {header_name!r} cannot override reserved transport header.")
        if raw_val is None or isinstance(raw_val, (dict, list)):
            raise ValueError(f"OTEL header {header_name!r} must have a scalar value.")
        header_value = str(raw_val).strip()
        if any(ch in header_value for ch in ("\r", "\n", "\x00")):
            raise ValueError(f"OTEL header {header_name!r} contains forbidden control characters.")
        if not header_value:
            continue
        lower_name = header_name.lower()
        if lower_name in seen_lower:
            parsed.pop(seen_lower[lower_name], None)
        seen_lower[lower_name] = header_name
        parsed[header_name] = header_value
    return parsed


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    _parsed_otel_headers: dict[str, str] = PrivateAttr(default_factory=dict)

    APP_ENV: str = "production"
    SERVICE_NAME: str = ""
    LOG_LEVEL: str = "INFO"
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
    DB_GRPC_TLS_REQUIRE_CLIENT_AUTH: bool = False

    # JSON Region, Business Profile & Article Ingest Paths
    REGION_PROFILES_DIR: str = "/etc/phedron/config/regions"
    BUSINESS_PROFILES_DIR: str = "/etc/phedron/config/businesses"
    ARTICLES_INGEST_FILE: str = "/etc/phedron/config/articles/articles.json"

    # OpenTelemetry Distributed Tracing
    OTEL_ENABLED: bool = False
    OTEL_SERVICE_NAME: str = "phedron-db-grpc"
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""
    OTEL_EXPORTER_OTLP_HEADERS: str = Field(default="", repr=False)
    OTEL_EXPORTER_OTLP_HEADERS_FILE: str = ""
    OTEL_SAMPLE_RATE: float = Field(default=1.0, ge=0.0, le=1.0)
    OTEL_LOG_CORRELATION: bool = True

    @model_validator(mode="after")
    def resolve_secrets(self) -> "Settings":
        self.POSTGRES_DSN = resolve_secret_value(
            name="POSTGRES_DSN",
            current_value=self.POSTGRES_DSN,
            file_path=self.POSTGRES_DSN_FILE,
            secrets_dir=self.SECRETS_DIR,
        )
        raw_otel_headers = _read_secret_or_config_file(
            name="OTEL_EXPORTER_OTLP_HEADERS",
            current_value=self.OTEL_EXPORTER_OTLP_HEADERS,
            file_path=self.OTEL_EXPORTER_OTLP_HEADERS_FILE,
            secrets_dir=self.SECRETS_DIR,
            required=False,
        )
        self._parsed_otel_headers = parse_otel_headers(raw_otel_headers)
        return self

    @property
    def asyncpg_dsn(self) -> str:
        # Accept either postgresql+asyncpg:// or postgresql://
        if self.POSTGRES_DSN.startswith("postgresql+asyncpg://"):
            return "postgresql://" + self.POSTGRES_DSN[len("postgresql+asyncpg://") :]
        return self.POSTGRES_DSN

    @property
    def otel_exporter_headers(self) -> dict[str, str]:
        return dict(self._parsed_otel_headers)

    @property
    def otel_traces_endpoint(self) -> str:
        base = self.OTEL_EXPORTER_OTLP_ENDPOINT.strip().rstrip("/")
        if not base:
            return ""
        if base.endswith("/v1/traces"):
            return base
        return f"{base}/v1/traces"

    @property
    def is_otel_active(self) -> bool:
        return self.OTEL_ENABLED

    @property
    def effective_service_name(self) -> str:
        return (
            self.SERVICE_NAME.strip()
            or self.OTEL_SERVICE_NAME.strip()
            or "phedron-db-grpc"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
