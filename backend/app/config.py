import json
import re
from functools import lru_cache
from pathlib import Path
from pydantic import Field, PrivateAttr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_SKIP_ISSUER_ENVS = {"test", "testing", "staging", "stage", "dev", "development"}
_HTTP_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_RESERVED_HEADER_NAMES = {"authorization", "content-length", "host"}


def _read_secret_or_config_file(
    *,
    name: str,
    current_value: str,
    file_path: str = "",
    secrets_dir: str = "/run/secrets",
    required: bool = True,
) -> str:
    """
    Use plaintext `.env`/environment value when non-empty; otherwise fall back to
    `<NAME>_FILE` or the container secrets store (`/run/secrets`, `/var/run/secrets`).
    """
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


def _normalize_header_pair(
    raw_name: str, raw_value: object, *, allow_authorization: bool = False
) -> tuple[str, str]:
    header_name = raw_name.strip()
    if not header_name or not _HTTP_HEADER_NAME_RE.match(header_name):
        raise ValueError(
            f"Invalid custom HTTP header name {raw_name!r}. Header names must follow RFC HTTP token syntax."
        )
    blocked = {"content-length", "host"} if allow_authorization else _RESERVED_HEADER_NAMES
    if header_name.lower() in blocked:
        raise ValueError(
            f"Custom HTTP header {header_name!r} cannot override reserved transport header."
        )

    if raw_value is None or isinstance(raw_value, dict):
        raise ValueError(f"Custom HTTP header {header_name!r} must have a scalar or list-of-scalars value.")
    if isinstance(raw_value, list):
        parts: list[str] = []
        for item in raw_value:
            if item is None or isinstance(item, (dict, list)):
                raise ValueError(f"Custom HTTP header {header_name!r} contains an unsupported nested item.")
            item_str = str(item).strip()
            if item_str:
                parts.append(item_str)
        header_value = ",".join(parts)
    elif isinstance(raw_value, bool):
        header_value = "true" if raw_value else "false"
    else:
        header_value = str(raw_value).strip()

    if any(ch in header_value for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Custom HTTP header {header_name!r} value contains forbidden control characters.")

    return header_name, header_value


def parse_custom_headers(
    raw_headers: str,
    *,
    env_name: str = "OMS_CUSTOM_HEADERS",
    allow_authorization: bool = False,
) -> dict[str, str]:
    """
    Parse dynamic outbound HTTP headers from either:
      1. JSON object string: '{"X-Custom-Header": "value", "X-List": ["a", "b"]}'
      2. Semicolon- or newline-delimited key=value / key:value pairs
    Returns normalized {header_name: header_value} preserving valid non-empty entries.
    """
    text = raw_headers.strip()
    if not text:
        return {}

    parsed: dict[str, str] = {}
    seen_lower: dict[str, str] = {}

    if text.startswith("{"):
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{env_name} contains invalid JSON: {exc}") from exc
        if not isinstance(loaded, dict):
            raise ValueError(f"{env_name} JSON must be an object mapping header names to values.")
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
                    f"Invalid {env_name} entry {item!r}. Expected JSON object or 'Header=Value' pairs."
                )
            entries.append((k, v))

    for raw_key, raw_val in entries:
        if not isinstance(raw_key, str):
            raise ValueError("Custom HTTP header keys must be strings.")
        name, value = _normalize_header_pair(
            raw_key, raw_val, allow_authorization=allow_authorization
        )
        if not value:
            continue
        lower_name = name.lower()
        if lower_name in seen_lower:
            parsed.pop(seen_lower[lower_name], None)
        seen_lower[lower_name] = name
        parsed[name] = value

    return parsed


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    _parsed_custom_headers: dict[str, str] = PrivateAttr(default_factory=dict)
    _parsed_otel_headers: dict[str, str] = PrivateAttr(default_factory=dict)

    # Runtime Environment & Structured NDJSON Logging (independent of OpenTelemetry)
    APP_ENV: str = "production"
    SERVICE_NAME: str = ""
    LOG_LEVEL: str = "INFO"
    SECRETS_DIR: str = "/run/secrets"

    # Server & Outbound TLS Policy
    TLS_ENABLED: bool = True
    TLS_CERT_FILE: str = "/etc/phedron/certs/tls.crt"
    TLS_KEY_FILE: str = "/etc/phedron/certs/tls.key"
    TLS_CA_FILE: str = ""
    TLS_REQUIRE_CLIENT_CERT: bool = False
    TLS_EXTRA_CA_BUNDLE: str = ""
    TLS_ALLOW_TLS12: bool = False
    TLS_SKIP_ISSUER_VALIDATION: bool = False
    TLS_RELOAD_INTERVAL_SECONDS: float = 5.0
    BACKEND_HOST: str = "0.0.0.0"
    BACKEND_PORT: int = 8443

    # Reverse Proxy / Load Balancer Real Client IP Policy
    # Empty TRUSTED_PROXY_CIDRS = direct exposure (ignore X-Forwarded-For / CF-Connecting-IP).
    TRUSTED_PROXY_CIDRS: str = ""
    REAL_IP_HEADERS: str = "CF-Connecting-IP,X-Forwarded-For"

    # Internal gRPC PostgreSQL Gateway (supports mTLS when client cert/key are provided)
    DB_GRPC_TARGET: str = "db-grpc:50051"
    DB_GRPC_TLS_ENABLED: bool = False
    DB_GRPC_TLS_CA_FILE: str = ""
    DB_GRPC_TLS_CLIENT_CERT_FILE: str = ""
    DB_GRPC_TLS_CLIENT_KEY_FILE: str = ""
    DB_GRPC_TIMEOUT_SECONDS: float = 10.0

    # CrowdSec Local API (LAPI) Wrapper (FAIL-OPEN background /v1/decisions/stream sync)
    CROWDSEC_ENABLED: bool = False
    CROWDSEC_LAPI_URL: str = ""
    CROWDSEC_LAPI_CERT_FILE: str = ""
    CROWDSEC_LAPI_KEY_FILE: str = ""
    CROWDSEC_LAPI_CA_FILE: str = ""
    CROWDSEC_LAPI_API_KEY: str = Field(default="", repr=False)
    CROWDSEC_LAPI_API_KEY_FILE: str = ""
    CROWDSEC_STREAM_INTERVAL_SECONDS: float = Field(default=10.0, ge=2.0, le=300.0)
    CROWDSEC_TIMEOUT_SECONDS: float = Field(default=2.0, ge=0.2, le=15.0)
    CROWDSEC_ENFORCE_IP_BANS: bool = False

    # Structured Security Logging (App -> CrowdSec Engine)
    SECURITY_LOG_FILE: str = ""
    SECURITY_ENUM_THRESHOLD: int = Field(default=10, ge=2, le=1000)
    SECURITY_ENUM_WINDOW_SECONDS: int = Field(default=60, ge=10, le=3600)

    # Optional Google Play Integrity Attestation Hook
    PLAY_INTEGRITY_ENABLED: bool = False
    PLAY_INTEGRITY_HEADER: str = "X-Play-Integrity-Token"
    PLAY_INTEGRITY_VERIFY_URL: str = ""

    # Keycloak OIDC & OAuth2 Authorization
    KEYCLOAK_URL: str
    KEYCLOAK_REALM: str
    KEYCLOAK_CLIENT_ID: str
    KEYCLOAK_AUDIENCE: str = ""
    ORDER_MANAGER_RESOURCE_ID: str = "order-manager"
    ORDER_MANAGER_ROLE: str = "operator"
    ADMIN_ROLE: str = "pac-admin"

    # External OMS Gateway (Configurable REST/JSON + CloudEvents Integration)
    OMS_API_BASE_URL: str
    OMS_OAUTH_TOKEN_URL: str
    OMS_CLIENT_ID: str
    OMS_CLIENT_SECRET: str = Field(default="", repr=False)
    OMS_CLIENT_SECRET_FILE: str = ""
    OMS_OAUTH_SCOPE: str = "openid email profile"

    # OMS Domain, Endpoints & Custom HTTP Headers (generic defaults; supply deployment config via .env/secrets)
    OMS_CLIENT_NO: str = "CLIENT_01"
    OMS_BUSINESS_CASE_NO: str = "STANDARD_DELIVERY"
    OMS_PLANNING_PATH: str = "/orders/plan"
    OMS_CONFIRM_PATH: str = "/orders/confirm"
    OMS_ABORT_PATH: str = "/orders/abort"
    OMS_CE_SOURCE: str = "urn:phedron:order-simulator"
    OMS_CE_TYPE_PLANNING: str = "urn:phedron:oms:order-planning:request"
    OMS_CE_TYPE_CONFIRM: str = "urn:phedron:oms:order-planning:confirm"
    OMS_CE_TYPE_ABORT: str = "urn:phedron:oms:order-planning:abort"
    OMS_CUSTOM_HEADERS: str = Field(default="", repr=False)
    OMS_CUSTOM_HEADERS_FILE: str = ""
    OMS_REQUEST_TIMEOUT_SECONDS: float = 30.0

    # JSON Region, Business Profile & Article Ingest Paths
    REGION_PROFILES_DIR: str = "/etc/phedron/config/regions"
    BUSINESS_PROFILES_DIR: str = "/etc/phedron/config/businesses"
    ARTICLES_INGEST_FILE: str = "/etc/phedron/config/articles/articles.json"

    # Scheduler
    SCHEDULER_ENABLED: bool = False
    SCHEDULER_INTERVAL_SECONDS: int = 300
    SCHEDULER_AREA_PROFILE_ID: int = 1
    SCHEDULER_BUSINESS_PROFILE_CODE: str = "ecom_food"
    SCHEDULER_CONCURRENCY: int = 5

    # Hybrid Collision Handling (Tier 1 In-Memory / Tier 2 Redis, Valkey, Dragonfly)
    # Leave REDIS_URL empty for single-node deployments; set REDIS_URL or REDIS_URL_FILE
    # (or mount /run/secrets/redis_url) for multi-replica distributed coordination.
    REDIS_URL: str = Field(default="", repr=False)
    REDIS_URL_FILE: str = ""
    DEPLOYMENT_REPLICAS: int = Field(default=1, ge=1, le=1000)
    COLLISION_REQUIRE_REDIS: bool = False
    COLLISION_DEFAULT_POLICY: str = "queue"
    COLLISION_LOCK_TTL_SECONDS: float = Field(default=30.0, ge=1.0, le=300.0)
    COLLISION_QUEUE_DEADLINE_SECONDS: float = Field(default=10.0, ge=0.5, le=120.0)
    COLLISION_RESULT_TTL_SECONDS: float = Field(default=5.0, ge=0.0, le=300.0)
    COLLISION_IDEMPOTENCY_TTL_SECONDS: float = Field(default=300.0, ge=0.0, le=86400.0)

    # OpenTelemetry Distributed Tracing & Structured Log Correlation
    OTEL_ENABLED: bool = False
    OTEL_SERVICE_NAME: str = "phedron-backend"
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""
    OTEL_EXPORTER_OTLP_HEADERS: str = Field(default="", repr=False)
    OTEL_EXPORTER_OTLP_HEADERS_FILE: str = ""
    OTEL_SAMPLE_RATE: float = Field(default=1.0, ge=0.0, le=1.0)
    OTEL_LOG_CORRELATION: bool = True
    OTEL_MAX_INGEST_BYTES: int = Field(default=262144, ge=4096, le=2097152)
    OTEL_MAX_INGEST_SPANS: int = Field(default=200, ge=1, le=1000)

    # HTTP / CORS
    CORS_ORIGINS: str = "https://localhost:8080,http://localhost:8080"

    @field_validator(
        "OMS_API_BASE_URL",
        "KEYCLOAK_URL",
        "OTEL_EXPORTER_OTLP_ENDPOINT",
        "CROWDSEC_LAPI_URL",
        "PLAY_INTEGRITY_VERIFY_URL",
        mode="before",
    )
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/") if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_and_resolve_settings(self) -> "Settings":
        env_normalized = self.APP_ENV.strip().lower()
        if self.TLS_SKIP_ISSUER_VALIDATION and env_normalized not in ALLOWED_SKIP_ISSUER_ENVS:
            raise ValueError(
                "TLS_SKIP_ISSUER_VALIDATION=true is only permitted in test/staging environments "
                f"(received APP_ENV={self.APP_ENV!r})."
            )
        for origin in self.cors_origin_list:
            if origin == "*" or "*" in origin:
                raise ValueError(
                    "CORS_ORIGINS must not contain wildcard '*' when authenticated credentials are enabled."
                )
            if not origin.startswith(("https://", "http://", "capacitor://")):
                raise ValueError(
                    f"Invalid CORS origin {origin!r}. Origins must start with https://, http://, or capacitor://."
                )
        self.OMS_CLIENT_SECRET = resolve_secret_value(
            name="OMS_CLIENT_SECRET",
            current_value=self.OMS_CLIENT_SECRET,
            file_path=self.OMS_CLIENT_SECRET_FILE,
            secrets_dir=self.SECRETS_DIR,
        )
        raw_custom_headers = _read_secret_or_config_file(
            name="OMS_CUSTOM_HEADERS",
            current_value=self.OMS_CUSTOM_HEADERS,
            file_path=self.OMS_CUSTOM_HEADERS_FILE,
            secrets_dir=self.SECRETS_DIR,
            required=False,
        )
        self._parsed_custom_headers = parse_custom_headers(raw_custom_headers)
        raw_otel_headers = _read_secret_or_config_file(
            name="OTEL_EXPORTER_OTLP_HEADERS",
            current_value=self.OTEL_EXPORTER_OTLP_HEADERS,
            file_path=self.OTEL_EXPORTER_OTLP_HEADERS_FILE,
            secrets_dir=self.SECRETS_DIR,
            required=False,
        )
        self._parsed_otel_headers = parse_custom_headers(
            raw_otel_headers,
            env_name="OTEL_EXPORTER_OTLP_HEADERS",
            allow_authorization=True,
        )
        self.CROWDSEC_LAPI_API_KEY = _read_secret_or_config_file(
            name="CROWDSEC_LAPI_API_KEY",
            current_value=self.CROWDSEC_LAPI_API_KEY,
            file_path=self.CROWDSEC_LAPI_API_KEY_FILE,
            secrets_dir=self.SECRETS_DIR,
            required=False,
        )
        self.REDIS_URL = _read_secret_or_config_file(
            name="REDIS_URL",
            current_value=self.REDIS_URL,
            file_path=self.REDIS_URL_FILE,
            secrets_dir=self.SECRETS_DIR,
            required=False,
        ).strip()
        if self.REDIS_URL and not self.REDIS_URL.startswith(("redis://", "rediss://", "unix://")):
            raise ValueError(
                "REDIS_URL must start with redis://, rediss://, or unix://."
            )
        policy_normalized = self.COLLISION_DEFAULT_POLICY.strip().lower().replace("-", "_")
        if policy_normalized not in ("queue", "single_winner"):
            raise ValueError(
                "COLLISION_DEFAULT_POLICY must be 'queue' or 'single_winner'."
            )
        self.COLLISION_DEFAULT_POLICY = policy_normalized
        if (self.COLLISION_REQUIRE_REDIS or self.DEPLOYMENT_REPLICAS > 1) and not self.REDIS_URL:
            raise ValueError(
                "REDIS_URL (or REDIS_URL_FILE / container secret) is required when "
                "DEPLOYMENT_REPLICAS > 1 or COLLISION_REQUIRE_REDIS=true to prevent split-brain locking."
            )
        if self.TLS_REQUIRE_CLIENT_CERT and not self.TLS_CA_FILE.strip():
            raise ValueError(
                "TLS_REQUIRE_CLIENT_CERT=true requires TLS_CA_FILE to verify client certificates."
            )
        lapi_url = self.CROWDSEC_LAPI_URL.strip()
        if lapi_url and not lapi_url.startswith(("https://", "http://")):
            raise ValueError("CROWDSEC_LAPI_URL must start with https:// or http://.")
        integrity_url = self.PLAY_INTEGRITY_VERIFY_URL.strip()
        if integrity_url and not integrity_url.startswith(("https://", "http://")):
            raise ValueError("PLAY_INTEGRITY_VERIFY_URL must start with https:// or http://.")
        # Validate TRUSTED_PROXY_CIDRS syntax eagerly on boot
        import ipaddress
        for raw_cidr in self.TRUSTED_PROXY_CIDRS.split(","):
            cidr = raw_cidr.strip()
            if cidr:
                ipaddress.ip_network(cidr, strict=False)
        return self

    @property
    def is_test_or_staging(self) -> bool:
        return self.APP_ENV.strip().lower() in ALLOWED_SKIP_ISSUER_ENVS

    @property
    def cors_origin_list(self) -> list[str]:
        origins: list[str] = []
        seen: set[str] = set()
        for raw in self.CORS_ORIGINS.split(","):
            cleaned = raw.strip().rstrip("/")
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                origins.append(cleaned)
        return origins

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
    def oms_custom_headers(self) -> dict[str, str]:
        return dict(self._parsed_custom_headers)

    @property
    def otel_exporter_headers(self) -> dict[str, str]:
        return dict(self._parsed_otel_headers)

    @property
    def otel_traces_endpoint(self) -> str:
        base = self.OTEL_EXPORTER_OTLP_ENDPOINT.strip().rstrip("/")
        if not base:
            return ""
        return base if base.endswith("/v1/traces") else f"{base}/v1/traces"

    @property
    def is_otel_active(self) -> bool:
        return bool(self.OTEL_ENABLED or self.OTEL_EXPORTER_OTLP_ENDPOINT.strip())

    @property
    def effective_service_name(self) -> str:
        return (
            self.SERVICE_NAME.strip()
            or self.OTEL_SERVICE_NAME.strip()
            or "phedron-backend"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
