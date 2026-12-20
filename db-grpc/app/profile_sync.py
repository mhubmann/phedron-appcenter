import hashlib
import json
import os
from pathlib import Path
from typing import Any, Literal
import asyncpg
from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator
from .config import Settings

DeliveryModeLiteral = Literal["fast", "normal", "slow"]
TemperatureClassLiteral = Literal[
    "AMBIENT",
    "CHILLED",
    "FROZEN",
    "CONTROLLED_ROOM",
    "DEEP_FROZEN",
]
IsicDivisionNameLiteral = Literal[
    "ISIC_DIVISION_NAME_UNSPECIFIED",
    "RETAIL",
    "WHOLESALE",
]
ChannelTypeLiteral = Literal[
    "CHANNEL_TYPE_UNSPECIFIED",
    "B2B",
    "B2C",
    "OMNI",
]

_DELIVERY_MODE_ALIASES: dict[str, DeliveryModeLiteral] = {
    "fast": "fast",
    "delivery_mode_fast": "fast",
    "normal": "normal",
    "delivery_mode_normal": "normal",
    "slow": "slow",
    "delivery_mode_slow": "slow",
}

_TEMPERATURE_CLASS_ALIASES: dict[str | int, TemperatureClassLiteral] = {
    1: "AMBIENT",
    "ambient": "AMBIENT",
    "temperature_class_ambient": "AMBIENT",
    2: "CHILLED",
    "chilled": "CHILLED",
    "temperature_class_chilled": "CHILLED",
    3: "FROZEN",
    "frozen": "FROZEN",
    "temperature_class_frozen": "FROZEN",
    4: "CONTROLLED_ROOM",
    "controlled_room": "CONTROLLED_ROOM",
    "temperature_class_controlled_room": "CONTROLLED_ROOM",
    5: "DEEP_FROZEN",
    "deep_frozen": "DEEP_FROZEN",
    "temperature_class_deep_frozen": "DEEP_FROZEN",
}

_ISIC_DIVISION_ALIASES: dict[str | int, IsicDivisionNameLiteral] = {
    0: "ISIC_DIVISION_NAME_UNSPECIFIED",
    "": "ISIC_DIVISION_NAME_UNSPECIFIED",
    "unspecified": "ISIC_DIVISION_NAME_UNSPECIFIED",
    "isic_division_name_unspecified": "ISIC_DIVISION_NAME_UNSPECIFIED",
    1: "RETAIL",
    "retail": "RETAIL",
    "isic_division_name_retail": "RETAIL",
    2: "WHOLESALE",
    "wholesale": "WHOLESALE",
    "isic_division_name_wholesale": "WHOLESALE",
}

_CHANNEL_TYPE_ALIASES: dict[str | int, ChannelTypeLiteral] = {
    0: "CHANNEL_TYPE_UNSPECIFIED",
    "": "CHANNEL_TYPE_UNSPECIFIED",
    "unspecified": "CHANNEL_TYPE_UNSPECIFIED",
    "channel_type_unspecified": "CHANNEL_TYPE_UNSPECIFIED",
    1: "B2B",
    "b2b": "B2B",
    "channel_type_b2b": "B2B",
    2: "B2C",
    "b2c": "B2C",
    "channel_type_b2c": "B2C",
    3: "OMNI",
    "omni": "OMNI",
    "omnichannel": "OMNI",
    "channel_type_omni": "OMNI",
}


class AllowedCityConfig(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    postal_code_patterns: list[str] = Field(default_factory=list)

    @field_validator("name", mode="before")
    @classmethod
    def strip_name(cls, val: Any) -> str:
        return str(val).strip()


class ConcurrentShoppersConfig(BaseModel):
    min: int = Field(default=1, ge=1)
    max: int = Field(default=10, ge=1)
    default_value: int = Field(
        default=5,
        ge=1,
        validation_alias=AliasChoices("default_value", "default"),
    )

    @model_validator(mode="after")
    def validate_bounds(self) -> "ConcurrentShoppersConfig":
        if self.max < self.min:
            raise ValueError(f"concurrent_shoppers.max ({self.max}) must be >= min ({self.min})")
        if not (self.min <= self.default_value <= self.max):
            raise ValueError(
                f"concurrent_shoppers.default_value ({self.default_value}) must be between min ({self.min}) and max ({self.max})"
            )
        return self


class RegionProfileConfig(BaseModel):
    config_version: str = "1.0"
    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    locale: str = Field(..., min_length=2, max_length=16)
    country_code: str = Field(..., min_length=2, max_length=2)
    core_city: str = Field(..., min_length=1, max_length=128)
    allowed_cities: list[AllowedCityConfig] = Field(default_factory=list)
    postal_code_patterns: list[str] = Field(default_factory=list)
    concurrent_shoppers: ConcurrentShoppersConfig = Field(default_factory=ConcurrentShoppersConfig)
    max_orders: int | None = Field(default=None, ge=0)
    default_order_count: int = Field(default=25, ge=0)
    existing_customer_ratio: float = Field(default=0.5, ge=0.0, le=1.0)
    default_mode: DeliveryModeLiteral = "normal"

    @field_validator("default_mode", mode="before")
    @classmethod
    def normalize_mode(cls, val: Any) -> DeliveryModeLiteral:
        if isinstance(val, str):
            mapped = _DELIVERY_MODE_ALIASES.get(val.strip().lower())
            if mapped is not None:
                return mapped
        raise ValueError(f"Unsupported default_mode {val!r}; expected fast, normal, or slow.")

    @field_validator("allowed_cities", mode="before")
    @classmethod
    def normalize_allowed_cities_input(cls, val: Any) -> list[dict[str, Any]]:
        if not val:
            return []
        normalized: list[dict[str, Any]] = []
        for item in val:
            if isinstance(item, str):
                normalized.append({"name": item, "postal_code_patterns": []})
            elif isinstance(item, dict):
                normalized.append(item)
            elif hasattr(item, "model_dump"):
                normalized.append(item.model_dump())
        return normalized

    @model_validator(mode="after")
    def validate_region(self) -> "RegionProfileConfig":
        self.country_code = self.country_code.upper()
        fallback_patterns = list(self.postal_code_patterns or [])

        if not self.allowed_cities:
            self.allowed_cities = [
                AllowedCityConfig(
                    name=self.core_city,
                    postal_code_patterns=fallback_patterns,
                )
            ]
        else:
            for city in self.allowed_cities:
                if not city.postal_code_patterns and fallback_patterns:
                    city.postal_code_patterns = list(fallback_patterns)

            if not any(c.name.lower() == self.core_city.lower() for c in self.allowed_cities):
                self.allowed_cities = [
                    AllowedCityConfig(
                        name=self.core_city,
                        postal_code_patterns=fallback_patterns,
                    ),
                    *self.allowed_cities,
                ]

        # Build deduplicated flattened union of postal_code_patterns across all allowed cities
        seen_patterns: set[str] = set()
        merged_patterns: list[str] = []
        for city in self.allowed_cities:
            for pat in city.postal_code_patterns:
                if pat not in seen_patterns:
                    seen_patterns.add(pat)
                    merged_patterns.append(pat)
        for pat in fallback_patterns:
            if pat not in seen_patterns:
                seen_patterns.add(pat)
                merged_patterns.append(pat)
        self.postal_code_patterns = merged_patterns

        if self.max_orders is not None and self.default_order_count > self.max_orders:
            raise ValueError(
                f"Region {self.name}: default_order_count ({self.default_order_count}) exceeds max_orders ({self.max_orders})"
            )
        return self


class RegionProfilesDocument(BaseModel):
    version: str = "1.0"
    profiles: list[RegionProfileConfig] = Field(..., min_length=1)


class TemperatureContributionConfig(BaseModel):
    temperature_class: TemperatureClassLiteral
    contribution_factor: int = Field(..., ge=1, le=100)

    @field_validator("temperature_class", mode="before")
    @classmethod
    def normalize_temperature_class(cls, val: Any) -> TemperatureClassLiteral:
        if isinstance(val, int) and val in _TEMPERATURE_CLASS_ALIASES:
            return _TEMPERATURE_CLASS_ALIASES[val]
        if isinstance(val, str):
            mapped = _TEMPERATURE_CLASS_ALIASES.get(val.strip().lower())
            if mapped is not None:
                return mapped
        raise ValueError(
            f"Unsupported temperature_class {val!r}; expected AMBIENT, CHILLED, FROZEN, CONTROLLED_ROOM, or DEEP_FROZEN."
        )


class ProfileTypeConfig(BaseModel):
    isic_division_name: IsicDivisionNameLiteral = "ISIC_DIVISION_NAME_UNSPECIFIED"
    isic_division_code: int = Field(default=0, ge=0, le=32767)
    isic_subdivision_name: str = Field(default="", max_length=256)
    isic_subdivision_code: int = Field(default=0, ge=0, le=32767)
    channel_type: ChannelTypeLiteral = "CHANNEL_TYPE_UNSPECIFIED"

    @field_validator("isic_division_name", mode="before")
    @classmethod
    def normalize_isic_division(cls, val: Any) -> IsicDivisionNameLiteral:
        if val is None:
            return "ISIC_DIVISION_NAME_UNSPECIFIED"
        if isinstance(val, int) and val in _ISIC_DIVISION_ALIASES:
            return _ISIC_DIVISION_ALIASES[val]
        if isinstance(val, str):
            mapped = _ISIC_DIVISION_ALIASES.get(val.strip().lower())
            if mapped is not None:
                return mapped
        raise ValueError(
            f"Unsupported isic_division_name {val!r}; expected RETAIL, WHOLESALE, or ISIC_DIVISION_NAME_UNSPECIFIED."
        )

    @field_validator("channel_type", mode="before")
    @classmethod
    def normalize_channel_type(cls, val: Any) -> ChannelTypeLiteral:
        if val is None:
            return "CHANNEL_TYPE_UNSPECIFIED"
        if isinstance(val, int) and val in _CHANNEL_TYPE_ALIASES:
            return _CHANNEL_TYPE_ALIASES[val]
        if isinstance(val, str):
            mapped = _CHANNEL_TYPE_ALIASES.get(val.strip().lower())
            if mapped is not None:
                return mapped
        raise ValueError(
            f"Unsupported channel_type {val!r}; expected B2B, B2C, OMNI, or CHANNEL_TYPE_UNSPECIFIED."
        )

    @field_validator("isic_subdivision_name", mode="before")
    @classmethod
    def strip_subdivision_name(cls, val: Any) -> str:
        return str(val or "").strip()

    @model_validator(mode="after")
    def validate_isic_codes(self) -> "ProfileTypeConfig":
        if self.isic_division_code != 0 and not (1 <= self.isic_division_code <= 99):
            raise ValueError(
                f"isic_division_code ({self.isic_division_code}) must be a 2-digit ISIC division (1..99) or 0 if unspecified."
            )
        if self.isic_subdivision_code != 0 and not (100 <= self.isic_subdivision_code <= 9999):
            raise ValueError(
                f"isic_subdivision_code ({self.isic_subdivision_code}) must be a 4-digit ISIC subdivision (100..9999) or 0 if unspecified."
            )
        return self


class BusinessProfileConfig(BaseModel):
    config_version: str = "1.1"
    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    description: str = ""
    profile_type: ProfileTypeConfig = Field(default_factory=ProfileTypeConfig)
    article_categories: list[str] = Field(..., min_length=1)
    average_order_lines: int = Field(..., ge=1)
    outlier_exceed_percentage: float = Field(default=10.0, ge=0.0, le=500.0)
    temperature_contribution: list[TemperatureContributionConfig] = Field(default_factory=list)

    @field_validator("profile_type", mode="before")
    @classmethod
    def default_profile_type_when_none(cls, val: Any) -> Any:
        return {} if val is None else val

    @model_validator(mode="after")
    def validate_temperature_weights(self) -> "BusinessProfileConfig":
        seen: set[str] = set()
        total = 0
        for item in self.temperature_contribution:
            if item.temperature_class in seen:
                raise ValueError(
                    f"Business profile {self.code!r}: duplicate temperature_class {item.temperature_class!r}."
                )
            seen.add(item.temperature_class)
            total += item.contribution_factor
        if total > 100:
            raise ValueError(
                f"Business profile {self.code!r}: sum of temperature_contribution factors ({total}) exceeds 100."
            )
        return self


class BusinessProfilesDocument(BaseModel):
    version: str = "1.1"
    profiles: list[BusinessProfileConfig] = Field(..., min_length=1)


class ArticleIngestItem(BaseModel):
    sku: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=256)
    category: str = Field(..., min_length=1, max_length=128)
    price: float = Field(..., ge=0.0)
    uom: str = Field(default="PCS", min_length=1, max_length=16)
    pack_unit_no: str = Field(default="PU1", min_length=1, max_length=64)
    temperature_class: TemperatureClassLiteral = "AMBIENT"
    active: bool = True

    @field_validator("temperature_class", mode="before")
    @classmethod
    def normalize_temperature_class(cls, val: Any) -> TemperatureClassLiteral:
        if isinstance(val, int) and val in _TEMPERATURE_CLASS_ALIASES:
            return _TEMPERATURE_CLASS_ALIASES[val]
        if isinstance(val, str):
            mapped = _TEMPERATURE_CLASS_ALIASES.get(val.strip().lower())
            if mapped is not None:
                return mapped
        raise ValueError(
            f"Unsupported temperature_class {val!r}; expected AMBIENT, CHILLED, FROZEN, CONTROLLED_ROOM, or DEEP_FROZEN."
        )


class ArticlesIngestDocument(BaseModel):
    version: str = "1.0"
    articles: list[ArticleIngestItem] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_unique_skus(self) -> "ArticlesIngestDocument":
        seen: set[str] = set()
        for item in self.articles:
            key = item.sku.strip()
            if key in seen:
                raise ValueError(f"Duplicate article SKU {key!r} in articles ingest file.")
            seen.add(key)
        return self


def _resolve_articles_ingest_file(configured_path: str) -> Path:
    cleaned = (configured_path or "").strip()
    default_container_file = "/etc/phedron/config/articles/articles.json"

    if cleaned:
        candidate = Path(cleaned)
        if candidate.is_file():
            return candidate.resolve()
        if candidate.exists():
            raise IsADirectoryError(
                f"Configured ARTICLES_INGEST_FILE must be a file, got directory: {cleaned!r}"
            )
        if cleaned != default_container_file:
            raise FileNotFoundError(
                f"Configured ARTICLES_INGEST_FILE not found: {cleaned!r}"
            )

    app_dir = Path(__file__).resolve().parent.parent
    local_candidate = app_dir / "config" / "articles" / "articles.json"
    if local_candidate.is_file():
        return local_candidate.resolve()

    cwd_candidate = Path(os.getcwd()) / "config" / "articles" / "articles.json"
    if cwd_candidate.is_file():
        return cwd_candidate.resolve()

    raise FileNotFoundError(
        f"Articles ingest JSON file not found (checked {cleaned or default_container_file!r} and {local_candidate})."
    )


def load_articles_ingest(settings: Settings) -> tuple[Path, ArticlesIngestDocument]:
    ingest_path = _resolve_articles_ingest_file(settings.ARTICLES_INGEST_FILE)
    raw = json.loads(ingest_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        doc = ArticlesIngestDocument.model_validate({"version": "1.0", "articles": raw})
    elif isinstance(raw, dict):
        doc = ArticlesIngestDocument.model_validate(raw)
    else:
        raise ValueError(f"Unsupported articles ingest JSON shape in {ingest_path}")
    return ingest_path, doc


def _resolve_existing_dir(configured_path: str, default_dir_name: str) -> Path:
    cleaned = (configured_path or "").strip()
    default_container_dir = f"/etc/phedron/config/{default_dir_name}"

    if cleaned:
        candidate = Path(cleaned)
        if candidate.is_dir():
            return candidate
        if candidate.exists():
            raise NotADirectoryError(
                f"Configured {default_dir_name} path must be a directory, got file: {cleaned!r}"
            )
        if cleaned != default_container_dir:
            raise FileNotFoundError(
                f"Configured {default_dir_name} directory not found: {cleaned!r}"
            )

    app_dir = Path(__file__).resolve().parent.parent
    local_candidate = app_dir / "config" / default_dir_name
    if local_candidate.is_dir():
        return local_candidate

    cwd_candidate = Path(os.getcwd()) / "config" / default_dir_name
    if cwd_candidate.is_dir():
        return cwd_candidate

    raise FileNotFoundError(
        f"No {default_dir_name} config directory found (checked {cleaned or default_container_dir!r} and {local_candidate})."
    )


def _collect_dir_json_files(dir_path: Path) -> list[Path]:
    base = dir_path.resolve()
    files: list[Path] = []
    for entry in sorted(base.iterdir(), key=lambda p: p.name.lower()):
        if entry.suffix.lower() != ".json" or not entry.is_file():
            continue
        resolved = entry.resolve()
        if resolved.is_file() and (
            resolved.parent == base or str(resolved).startswith(str(base) + os.sep)
        ):
            files.append(resolved)
    return files


def _parse_region_json_file(file_path: Path) -> tuple[str, list[RegionProfileConfig]]:
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        version = "1.0"
        profiles = [RegionProfileConfig.model_validate({**item, "config_version": version}) for item in raw]
        return version, profiles
    if isinstance(raw, dict) and "profiles" in raw:
        version = str(raw.get("version") or "1.0")
        doc = RegionProfilesDocument.model_validate(raw)
        for prof in doc.profiles:
            prof.config_version = doc.version
        return version, doc.profiles
    if isinstance(raw, dict):
        version = str(raw.get("version") or "1.0")
        profile_payload = {k: v for k, v in raw.items() if k != "version"}
        profile_payload["config_version"] = version
        return version, [RegionProfileConfig.model_validate(profile_payload)]
    raise ValueError(f"Unsupported region config JSON shape in {file_path}")


def _parse_business_json_file(file_path: Path) -> tuple[str, list[BusinessProfileConfig]]:
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        version = "1.0"
        profiles = [
            BusinessProfileConfig.model_validate({**item, "config_version": version})
            for item in raw
        ]
        return version, profiles
    if isinstance(raw, dict) and "profiles" in raw:
        version = str(raw.get("version") or "1.0")
        doc = BusinessProfilesDocument.model_validate(raw)
        for prof in doc.profiles:
            prof.config_version = doc.version
        return version, doc.profiles
    if isinstance(raw, dict):
        version = str(raw.get("version") or "1.0")
        profile_payload = {k: v for k, v in raw.items() if k != "version"}
        profile_payload["config_version"] = version
        return version, [BusinessProfileConfig.model_validate(profile_payload)]
    raise ValueError(f"Unsupported business config JSON shape in {file_path}")


class ProfileSyncManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._last_digest: str | None = None

    def _collect_sources(
        self,
        *,
        dir_setting: str,
        default_dir_name: str,
    ) -> list[Path]:
        target_dir = _resolve_existing_dir(dir_setting, default_dir_name)
        files = _collect_dir_json_files(target_dir)
        if not files:
            raise FileNotFoundError(
                f"No *.json config files found directly under {target_dir}"
            )
        return files

    def _load_documents(self) -> tuple[RegionProfilesDocument, BusinessProfilesDocument, str]:
        region_files = self._collect_sources(
            dir_setting=self._settings.REGION_PROFILES_DIR,
            default_dir_name="regions",
        )
        business_files = self._collect_sources(
            dir_setting=self._settings.BUSINESS_PROFILES_DIR,
            default_dir_name="businesses",
        )

        hasher = hashlib.sha256()

        merged_regions: dict[str, RegionProfileConfig] = {}
        seen_regions: set[str] = set()
        reg_version = "1.0"

        for src_path in region_files:
            raw_text = src_path.read_text(encoding="utf-8")
            hasher.update(str(src_path).encode("utf-8"))
            hasher.update(b"\n")
            hasher.update(raw_text.encode("utf-8"))
            hasher.update(b"\n---\n")

            file_version, file_profiles = _parse_region_json_file(src_path)
            if file_version:
                reg_version = file_version

            for prof in file_profiles:
                code_key = prof.code.lower()
                if code_key in seen_regions:
                    raise ValueError(
                        f"Duplicate region code {prof.code!r} found across region configs in {src_path.parent}"
                    )
                seen_regions.add(code_key)
                merged_regions[code_key] = prof

        merged_businesses: dict[str, BusinessProfileConfig] = {}
        seen_businesses: set[str] = set()
        biz_version = "1.0"

        for src_path in business_files:
            raw_text = src_path.read_text(encoding="utf-8")
            hasher.update(str(src_path).encode("utf-8"))
            hasher.update(b"\n")
            hasher.update(raw_text.encode("utf-8"))
            hasher.update(b"\n---\n")

            file_version, file_profiles = _parse_business_json_file(src_path)
            if file_version:
                biz_version = file_version

            for prof in file_profiles:
                code_key = prof.code.lower()
                if code_key in seen_businesses:
                    raise ValueError(
                        f"Duplicate business code {prof.code!r} found across business configs in {src_path.parent}"
                    )
                seen_businesses.add(code_key)
                merged_businesses[code_key] = prof

        digest = hasher.hexdigest()
        region_doc = RegionProfilesDocument(
            version=reg_version,
            profiles=list(merged_regions.values()),
        )
        business_doc = BusinessProfilesDocument(
            version=biz_version,
            profiles=list(merged_businesses.values()),
        )
        return region_doc, business_doc, digest

    async def ensure_schema_and_sync(
        self, pool: asyncpg.Pool, force: bool = False
    ) -> tuple[bool, int, int]:
        region_doc, business_doc, digest = self._load_documents()
        if not force and self._last_digest == digest:
            return False, len(region_doc.profiles), len(business_doc.profiles)

        async with pool.acquire() as conn:
            async with conn.transaction():
                ddl_statements = [
                    "CREATE EXTENSION IF NOT EXISTS pgcrypto;",
                    """
                    CREATE TABLE IF NOT EXISTS area_profiles (
                        id SERIAL PRIMARY KEY,
                        config_version VARCHAR(32) NOT NULL DEFAULT '1.0',
                        code VARCHAR(64) NOT NULL UNIQUE,
                        name VARCHAR(100) NOT NULL UNIQUE,
                        locale VARCHAR(16) NOT NULL,
                        country_code VARCHAR(2) NOT NULL,
                        default_city VARCHAR(128) NOT NULL,
                        allowed_cities JSONB NOT NULL DEFAULT '[]'::jsonb,
                        postal_code_patterns JSONB NOT NULL DEFAULT '[]'::jsonb,
                        default_order_count INTEGER NOT NULL CHECK (default_order_count >= 0),
                        max_orders BIGINT NULL CHECK (max_orders IS NULL OR max_orders >= 0),
                        existing_customer_ratio NUMERIC(4, 3) NOT NULL CHECK (existing_customer_ratio >= 0.0 AND existing_customer_ratio <= 1.0),
                        default_mode VARCHAR(16) NOT NULL CHECK (default_mode IN ('fast', 'normal', 'slow')),
                        min_concurrency INTEGER NOT NULL DEFAULT 1 CHECK (min_concurrency >= 1),
                        max_concurrency INTEGER NOT NULL DEFAULT 10 CHECK (max_concurrency >= min_concurrency),
                        default_concurrency INTEGER NOT NULL DEFAULT 5 CHECK (default_concurrency >= min_concurrency AND default_concurrency <= max_concurrency),
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """,
                    """
                    CREATE TABLE IF NOT EXISTS business_profiles (
                        id SERIAL PRIMARY KEY,
                        config_version VARCHAR(32) NOT NULL DEFAULT '1.1',
                        code VARCHAR(64) NOT NULL UNIQUE,
                        name VARCHAR(100) NOT NULL UNIQUE,
                        description TEXT NOT NULL DEFAULT '',
                        isic_division_name VARCHAR(32) NOT NULL DEFAULT 'ISIC_DIVISION_NAME_UNSPECIFIED',
                        isic_division_code SMALLINT NOT NULL DEFAULT 0,
                        isic_subdivision_name VARCHAR(256) NOT NULL DEFAULT '',
                        isic_subdivision_code SMALLINT NOT NULL DEFAULT 0,
                        channel_type VARCHAR(32) NOT NULL DEFAULT 'CHANNEL_TYPE_UNSPECIFIED',
                        article_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
                        average_order_lines INTEGER NOT NULL CHECK (average_order_lines >= 1),
                        outlier_exceed_percentage NUMERIC(6, 2) NOT NULL DEFAULT 10.00 CHECK (outlier_exceed_percentage >= 0),
                        temperature_contribution JSONB NOT NULL DEFAULT '[]'::jsonb,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """,
                    """
                    CREATE TABLE IF NOT EXISTS customers (
                        id BIGSERIAL PRIMARY KEY,
                        customer_no VARCHAR(64) NOT NULL UNIQUE CHECK (customer_no ~ '^[A-Za-z0-9_-]+$'),
                        customer_type VARCHAR(24) NOT NULL DEFAULT 'PRIVATE' CHECK (customer_type IN ('PRIVATE', 'BUSINESS', 'GOVERNMENTAL')),
                        customer_classification VARCHAR(4) NOT NULL DEFAULT 'BX' CHECK (customer_classification IN ('AX', 'AY', 'AZ', 'BX', 'BY', 'BZ', 'CX', 'CY', 'CZ')),
                        region_profiles JSONB NOT NULL DEFAULT '[]'::jsonb,
                        area_profile_id INTEGER NOT NULL REFERENCES area_profiles(id) ON DELETE RESTRICT,
                        email VARCHAR(256) NOT NULL DEFAULT '',
                        phone VARCHAR(64) NOT NULL DEFAULT '',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """,
                    "CREATE INDEX IF NOT EXISTS idx_customers_area_profile ON customers(area_profile_id);",
                    """
                    CREATE TABLE IF NOT EXISTS articles (
                        id SERIAL PRIMARY KEY,
                        sku VARCHAR(64) NOT NULL UNIQUE,
                        name VARCHAR(256) NOT NULL,
                        category VARCHAR(128) NOT NULL,
                        price NUMERIC(10, 2) NOT NULL CHECK (price >= 0),
                        uom VARCHAR(16) NOT NULL DEFAULT 'PCS',
                        pack_unit_no VARCHAR(64) NOT NULL DEFAULT 'PU1',
                        temperature_class VARCHAR(32) NOT NULL DEFAULT 'AMBIENT',
                        active BOOLEAN NOT NULL DEFAULT TRUE
                    );
                    """,
                    "CREATE INDEX IF NOT EXISTS idx_articles_active ON articles(active);",
                    """
                    CREATE TABLE IF NOT EXISTS simulation_runs (
                        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                        area_profile_id INTEGER NOT NULL REFERENCES area_profiles(id) ON DELETE RESTRICT,
                        business_profile_id INTEGER REFERENCES business_profiles(id) ON DELETE RESTRICT,
                        mode VARCHAR(16) NOT NULL CHECK (mode IN ('fast', 'normal', 'slow')),
                        concurrency INTEGER NOT NULL DEFAULT 5 CHECK (concurrency >= 1),
                        existing_customer_ratio NUMERIC(4, 3) NOT NULL DEFAULT 0.500,
                        target_orders INTEGER NOT NULL CHECK (target_orders > 0),
                        average_order_lines INTEGER NOT NULL DEFAULT 12 CHECK (average_order_lines >= 1),
                        outlier_exceed_percentage NUMERIC(6, 2) NOT NULL DEFAULT 10.00 CHECK (outlier_exceed_percentage >= 0),
                        article_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
                        temperature_contribution JSONB NOT NULL DEFAULT '[]'::jsonb,
                        completed_orders INTEGER NOT NULL DEFAULT 0,
                        failed_orders INTEGER NOT NULL DEFAULT 0,
                        aborted_orders INTEGER NOT NULL DEFAULT 0,
                        new_customers_created INTEGER NOT NULL DEFAULT 0,
                        existing_customers_reused INTEGER NOT NULL DEFAULT 0,
                        timeslot_adjustments INTEGER NOT NULL DEFAULT 0,
                        triggered_by VARCHAR(128) NOT NULL DEFAULT 'manual',
                        created_by VARCHAR(128) NOT NULL DEFAULT 'n/a',
                        status VARCHAR(32) NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
                        event_log JSONB NOT NULL DEFAULT '[]'::jsonb,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        finished_at TIMESTAMPTZ
                    );
                    """,
                    "CREATE INDEX IF NOT EXISTS idx_simulation_runs_started_at ON simulation_runs(started_at DESC);",
                    "ALTER TABLE simulation_runs ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ;",
                    "UPDATE simulation_runs SET created_at = COALESCE(started_at, NOW()) WHERE created_at IS NULL;",
                    "ALTER TABLE simulation_runs ALTER COLUMN created_at SET NOT NULL;",
                    "ALTER TABLE simulation_runs ALTER COLUMN created_at SET DEFAULT NOW();",
                    "ALTER TABLE simulation_runs ADD COLUMN IF NOT EXISTS created_by VARCHAR(128) NOT NULL DEFAULT 'n/a';",
                    "ALTER TABLE simulation_runs ADD COLUMN IF NOT EXISTS article_categories JSONB NOT NULL DEFAULT '[]'::jsonb;",
                    "ALTER TABLE simulation_runs ADD COLUMN IF NOT EXISTS temperature_contribution JSONB NOT NULL DEFAULT '[]'::jsonb;",
                    "CREATE INDEX IF NOT EXISTS idx_simulation_runs_created_at ON simulation_runs(created_at DESC);",
                    """
                    WITH ranked_running AS (
                        SELECT id,
                               ROW_NUMBER() OVER (PARTITION BY area_profile_id ORDER BY started_at ASC, created_at ASC) AS rn
                        FROM simulation_runs
                        WHERE status = 'running'
                    )
                    UPDATE simulation_runs r
                    SET status = 'queued'
                    FROM ranked_running rr
                    WHERE r.id = rr.id AND rr.rn > 1;
                    """,
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_simulation_runs_one_running_per_region ON simulation_runs(area_profile_id) WHERE status = 'running';",
                    "CREATE INDEX IF NOT EXISTS idx_simulation_runs_queue_order ON simulation_runs(area_profile_id, created_at ASC) WHERE status = 'queued';",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS config_version VARCHAR(32) NOT NULL DEFAULT '1.0';",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS code VARCHAR(64);",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS allowed_cities JSONB NOT NULL DEFAULT '[]'::jsonb;",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS postal_code_patterns JSONB NOT NULL DEFAULT '[]'::jsonb;",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS min_concurrency INTEGER NOT NULL DEFAULT 1;",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS max_concurrency INTEGER NOT NULL DEFAULT 10;",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS max_orders BIGINT NULL;",
                    "ALTER TABLE area_profiles ALTER COLUMN max_orders TYPE BIGINT;",
                    "ALTER TABLE area_profiles DROP CONSTRAINT IF EXISTS area_profiles_max_orders_check;",
                    "ALTER TABLE area_profiles ADD CONSTRAINT area_profiles_max_orders_check CHECK (max_orders IS NULL OR max_orders >= 0);",
                    "ALTER TABLE area_profiles DROP CONSTRAINT IF EXISTS area_profiles_default_order_count_check;",
                    "ALTER TABLE area_profiles ADD CONSTRAINT area_profiles_default_order_count_check CHECK (default_order_count >= 0);",
                    "ALTER TABLE area_profiles DROP CONSTRAINT IF EXISTS area_profiles_default_mode_check;",
                    "ALTER TABLE area_profiles ADD CONSTRAINT area_profiles_default_mode_check CHECK (default_mode IN ('fast', 'normal', 'slow'));",
                    "ALTER TABLE simulation_runs DROP CONSTRAINT IF EXISTS simulation_runs_mode_check;",
                    "ALTER TABLE simulation_runs ADD CONSTRAINT simulation_runs_mode_check CHECK (mode IN ('fast', 'normal', 'slow'));",
                    "UPDATE area_profiles SET code = LOWER(REGEXP_REPLACE(name, '[^a-zA-Z0-9]+', '-', 'g')) WHERE code IS NULL;",
                    "ALTER TABLE area_profiles ALTER COLUMN code SET NOT NULL;",
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_area_profiles_code ON area_profiles(code);",
                    """
                    CREATE TABLE IF NOT EXISTS business_profiles (
                        id SERIAL PRIMARY KEY,
                        config_version VARCHAR(32) NOT NULL DEFAULT '1.1',
                        code VARCHAR(64) NOT NULL UNIQUE,
                        name VARCHAR(100) NOT NULL UNIQUE,
                        description TEXT NOT NULL DEFAULT '',
                        isic_division_name VARCHAR(32) NOT NULL DEFAULT 'ISIC_DIVISION_NAME_UNSPECIFIED',
                        isic_division_code SMALLINT NOT NULL DEFAULT 0,
                        isic_subdivision_name VARCHAR(256) NOT NULL DEFAULT '',
                        isic_subdivision_code SMALLINT NOT NULL DEFAULT 0,
                        channel_type VARCHAR(32) NOT NULL DEFAULT 'CHANNEL_TYPE_UNSPECIFIED',
                        article_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
                        average_order_lines INTEGER NOT NULL CHECK (average_order_lines >= 1),
                        outlier_exceed_percentage NUMERIC(6, 2) NOT NULL DEFAULT 10.00 CHECK (outlier_exceed_percentage >= 0),
                        temperature_contribution JSONB NOT NULL DEFAULT '[]'::jsonb,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """,
                    "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS config_version VARCHAR(32) NOT NULL DEFAULT '1.1';",
                    "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS isic_division_name VARCHAR(32) NOT NULL DEFAULT 'ISIC_DIVISION_NAME_UNSPECIFIED';",
                    "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS isic_division_code SMALLINT NOT NULL DEFAULT 0;",
                    "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS isic_subdivision_name VARCHAR(256) NOT NULL DEFAULT '';",
                    "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS isic_subdivision_code SMALLINT NOT NULL DEFAULT 0;",
                    "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS channel_type VARCHAR(32) NOT NULL DEFAULT 'CHANNEL_TYPE_UNSPECIFIED';",
                    "ALTER TABLE business_profiles DROP CONSTRAINT IF EXISTS business_profiles_isic_division_name_check;",
                    "ALTER TABLE business_profiles ADD CONSTRAINT business_profiles_isic_division_name_check CHECK (isic_division_name IN ('ISIC_DIVISION_NAME_UNSPECIFIED', 'RETAIL', 'WHOLESALE'));",
                    "ALTER TABLE business_profiles DROP CONSTRAINT IF EXISTS business_profiles_isic_division_code_check;",
                    "ALTER TABLE business_profiles ADD CONSTRAINT business_profiles_isic_division_code_check CHECK (isic_division_code >= 0 AND isic_division_code <= 32767);",
                    "ALTER TABLE business_profiles DROP CONSTRAINT IF EXISTS business_profiles_isic_subdivision_code_check;",
                    "ALTER TABLE business_profiles ADD CONSTRAINT business_profiles_isic_subdivision_code_check CHECK (isic_subdivision_code >= 0 AND isic_subdivision_code <= 32767);",
                    "ALTER TABLE business_profiles DROP CONSTRAINT IF EXISTS business_profiles_channel_type_check;",
                    "ALTER TABLE business_profiles ADD CONSTRAINT business_profiles_channel_type_check CHECK (channel_type IN ('CHANNEL_TYPE_UNSPECIFIED', 'B2B', 'B2C', 'OMNI'));",
                    "ALTER TABLE business_profiles ADD COLUMN IF NOT EXISTS temperature_contribution JSONB NOT NULL DEFAULT '[]'::jsonb;",
                    "ALTER TABLE articles ADD COLUMN IF NOT EXISTS temperature_class VARCHAR(32) NOT NULL DEFAULT 'AMBIENT';",
                    "ALTER TABLE articles DROP CONSTRAINT IF EXISTS articles_temperature_class_check;",
                    "ALTER TABLE articles ADD CONSTRAINT articles_temperature_class_check CHECK (temperature_class IN ('AMBIENT', 'CHILLED', 'FROZEN', 'CONTROLLED_ROOM', 'DEEP_FROZEN'));",
                    "ALTER TABLE simulation_runs ADD COLUMN IF NOT EXISTS business_profile_id INTEGER REFERENCES business_profiles(id) ON DELETE RESTRICT;",
                    "ALTER TABLE simulation_runs ADD COLUMN IF NOT EXISTS average_order_lines INTEGER NOT NULL DEFAULT 12;",
                    "ALTER TABLE simulation_runs ADD COLUMN IF NOT EXISTS outlier_exceed_percentage NUMERIC(6, 2) NOT NULL DEFAULT 10.00;",
                    "ALTER TABLE customers ADD COLUMN IF NOT EXISTS customer_no VARCHAR(64);",
                    "ALTER TABLE customers ADD COLUMN IF NOT EXISTS customer_type VARCHAR(24) NOT NULL DEFAULT 'PRIVATE';",
                    "ALTER TABLE customers ADD COLUMN IF NOT EXISTS customer_classification VARCHAR(4) NOT NULL DEFAULT 'BX';",
                    "ALTER TABLE customers ADD COLUMN IF NOT EXISTS region_profiles JSONB NOT NULL DEFAULT '[]'::jsonb;",
                    """
                    CREATE TABLE IF NOT EXISTS customer_addresses (
                        id BIGSERIAL PRIMARY KEY,
                        customer_id BIGINT NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                        first_name VARCHAR(100) NOT NULL,
                        last_name VARCHAR(100) NOT NULL DEFAULT '',
                        street VARCHAR(150) NOT NULL,
                        house_no VARCHAR(20) NOT NULL,
                        postal_code VARCHAR(20) NOT NULL,
                        place_name VARCHAR(100) NOT NULL,
                        country VARCHAR(60) NOT NULL,
                        latitude DOUBLE PRECISION NULL CHECK (latitude IS NULL OR (latitude >= -90 AND latitude <= 90)),
                        longitude DOUBLE PRECISION NULL CHECK (longitude IS NULL OR (longitude >= -180 AND longitude <= 180)),
                        address_detail VARCHAR(255) NOT NULL DEFAULT '',
                        instructions VARCHAR(255) NOT NULL DEFAULT '',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        CONSTRAINT chk_geo_location_pair CHECK (
                            (latitude IS NULL AND longitude IS NULL) OR (latitude IS NOT NULL AND longitude IS NOT NULL)
                        )
                    );
                    """,
                    "CREATE INDEX IF NOT EXISTS idx_customer_addresses_customer_id ON customer_addresses(customer_id);",
                    "CREATE INDEX IF NOT EXISTS idx_customer_addresses_region_lookup ON customer_addresses(country, place_name, postal_code);",
                    "CREATE INDEX IF NOT EXISTS idx_customers_region_profiles_gin ON customers USING GIN (region_profiles);",
                    """
                    DO $$
                    BEGIN
                        IF EXISTS (
                            SELECT 1 FROM information_schema.columns
                            WHERE table_schema = 'public'
                              AND table_name = 'customers'
                              AND column_name = 'external_customer_no'
                        ) THEN
                            UPDATE customers
                            SET customer_no = external_customer_no
                            WHERE customer_no IS NULL AND external_customer_no IS NOT NULL;

                            UPDATE customers c
                            SET region_profiles = jsonb_build_array(ap.code)
                            FROM area_profiles ap
                            WHERE ap.id = c.area_profile_id
                              AND (c.region_profiles IS NULL OR jsonb_array_length(c.region_profiles) = 0);

                            INSERT INTO customer_addresses (
                                customer_id, first_name, last_name, street, house_no,
                                postal_code, place_name, country
                            )
                            SELECT
                                c.id,
                                LEFT(COALESCE(c.first_name, 'Customer'), 100),
                                LEFT(COALESCE(c.last_name, ''), 100),
                                LEFT(COALESCE(c.street, 'Main Street'), 150),
                                LEFT(COALESCE(c.house_number, '1'), 20),
                                LEFT(COALESCE(c.postal_code, '00000'), 20),
                                LEFT(COALESCE(c.city, 'Madrid'), 100),
                                LEFT(COALESCE(c.country_code, 'ES'), 60)
                            FROM customers c
                            WHERE NOT EXISTS (
                                SELECT 1 FROM customer_addresses ca WHERE ca.customer_id = c.id
                            );

                            ALTER TABLE customers DROP COLUMN IF EXISTS external_customer_no;
                            ALTER TABLE customers DROP COLUMN IF EXISTS first_name;
                            ALTER TABLE customers DROP COLUMN IF EXISTS last_name;
                            ALTER TABLE customers DROP COLUMN IF EXISTS street;
                            ALTER TABLE customers DROP COLUMN IF EXISTS house_number;
                            ALTER TABLE customers DROP COLUMN IF EXISTS postal_code;
                            ALTER TABLE customers DROP COLUMN IF EXISTS city;
                            ALTER TABLE customers DROP COLUMN IF EXISTS country_code;
                        END IF;
                    END $$;
                    """,
                    "ALTER TABLE customers ALTER COLUMN customer_no SET NOT NULL;",
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_customer_no_unique ON customers(customer_no);",
                    """
                    UPDATE articles SET temperature_class = CASE sku
                        WHEN 'ART-1001' THEN 'CHILLED'
                        WHEN 'ART-1002' THEN 'CHILLED'
                        WHEN 'ART-1009' THEN 'CHILLED'
                        WHEN 'ART-1010' THEN 'CHILLED'
                        WHEN 'ART-1011' THEN 'CHILLED'
                        WHEN 'ART-1012' THEN 'CHILLED'
                        WHEN 'ART-1013' THEN 'CHILLED'
                        WHEN 'ART-1014' THEN 'CONTROLLED_ROOM'
                        WHEN 'ART-1017' THEN 'CHILLED'
                        WHEN 'ART-1025' THEN 'CHILLED'
                        WHEN 'ART-1026' THEN 'CHILLED'
                        WHEN 'ART-1027' THEN 'CHILLED'
                        WHEN 'ART-1028' THEN 'FROZEN'
                        WHEN 'ART-1029' THEN 'CHILLED'
                        WHEN 'ART-1030' THEN 'FROZEN'
                        ELSE temperature_class
                    END
                    WHERE temperature_class = 'AMBIENT'
                      AND sku IN (
                        'ART-1001','ART-1002','ART-1009','ART-1010','ART-1011',
                        'ART-1012','ART-1013','ART-1014','ART-1017','ART-1025',
                        'ART-1026','ART-1027','ART-1028','ART-1029','ART-1030'
                      );
                    """,
                    """
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM articles LIMIT 1) THEN
                            INSERT INTO articles (sku, name, category, price, uom, pack_unit_no, temperature_class, active)
                            VALUES
                                ('ART-1041', 'Frozen Organic Garden Peas 750g', 'Fresh Produce', 2.35, 'PCS', 'PU-750G', 'FROZEN', TRUE),
                                ('ART-1042', 'Frozen Wild Blueberries 500g', 'Fresh Produce', 4.40, 'PCS', 'PU-500G', 'FROZEN', TRUE),
                                ('ART-1043', 'Artisan Vanilla Gelato 500ml', 'Dairy & Chilled', 5.20, 'PCS', 'PU-500ML', 'DEEP_FROZEN', TRUE),
                                ('ART-1044', 'Deep-Frozen Yellowfin Tuna Steaks 2x140g', 'Fresh & Seafood', 9.90, 'PACKUNITS', 'PU-2X140', 'DEEP_FROZEN', TRUE),
                                ('ART-1045', 'Frozen Stonebaked Garlic Baguettes (2 Pack)', 'Bakery', 2.85, 'PACKUNITS', 'PU-2', 'FROZEN', TRUE),
                                ('ART-1046', 'Dark Chocolate Sorbet 500ml', 'Dairy & Chilled', 4.95, 'PCS', 'PU-500ML', 'DEEP_FROZEN', TRUE),
                                ('ART-2001', 'Heavyweight Organic Cotton Crew Tee — Charcoal', 'Apparel & Tops', 34.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
                                ('ART-2002', 'Oxford Button-Down Linen Shirt — Ivory', 'Apparel & Tops', 68.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
                                ('ART-2003', 'Selvedge Tapered Denim Jeans — Indigo', 'Bottoms & Outerwear', 115.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
                                ('ART-2004', 'Water-Repellent Waxed Field Jacket — Olive', 'Bottoms & Outerwear', 189.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
                                ('ART-2005', 'Full-Grain Leather Chelsea Boots — Espresso', 'Footwear', 165.00, 'PACKUNITS', 'PU-PAIR', 'AMBIENT', TRUE),
                                ('ART-2006', 'Minimalist Suede Court Trainers — Sand', 'Footwear', 110.00, 'PACKUNITS', 'PU-PAIR', 'AMBIENT', TRUE),
                                ('ART-2007', 'Vegetable-Tanned Crossbody Tote Bag', 'Leather Goods & Bags', 210.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
                                ('ART-2008', 'Full-Grain Bridle Leather Belt — Black', 'Leather Goods & Bags', 55.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
                                ('ART-2009', 'Fine Merino Ribbed Scarf — Slate', 'Seasonal Accessories', 48.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
                                ('ART-2010', 'Acetate Polarized Wayfarer Sunglasses', 'Seasonal Accessories', 92.00, 'PCS', 'PU-1', 'AMBIENT', TRUE),
                                ('ART-3001', 'Amoxicillin 500mg Capsules (100x Blister Case)', 'Prescription Medications', 42.50, 'PACKUNITS', 'PU-100', 'AMBIENT', TRUE),
                                ('ART-3002', 'Atorvastatin 20mg Film-Coated Tablets (90x)', 'Prescription Medications', 36.80, 'PACKUNITS', 'PU-90', 'AMBIENT', TRUE),
                                ('ART-3003', 'Insulin Glargine 100 U/ml Prefilled Pens (5x3ml)', 'Prescription Medications', 128.00, 'PACKUNITS', 'PU-5', 'CHILLED', TRUE),
                                ('ART-3004', 'Ibuprofen 400mg Liqui-Gels (240x Pharmacy Pack)', 'Over-the-Counter (OTC)', 24.90, 'PACKUNITS', 'PU-240', 'AMBIENT', TRUE),
                                ('ART-3005', 'Cetirizine 10mg Antihistamine Tabs (180x)', 'Over-the-Counter (OTC)', 19.60, 'PACKUNITS', 'PU-180', 'AMBIENT', TRUE),
                                ('ART-3006', 'Monoclonal Antibody Infusion Vial 150mg/ml', 'Cold-Chain Biologics', 640.00, 'PCS', 'PU-VIAL', 'CHILLED', TRUE),
                                ('ART-3007', 'Pneumococcal Conjugate Vaccine (10-Dose Carton)', 'Cold-Chain Biologics', 395.00, 'PACKUNITS', 'PU-10', 'CHILLED', TRUE),
                                ('ART-3008', 'Frozen Cryopreserved Cellular Therapy Suspension', 'Cold-Chain Biologics', 980.00, 'PCS', 'PU-1', 'FROZEN', TRUE),
                                ('ART-3009', 'Fresh-Frozen Plasma Reference Reagent 250ml', 'Cold-Chain Biologics', 215.00, 'PCS', 'PU-250ML', 'FROZEN', TRUE),
                                ('ART-3010', 'Ceramide Barrier Repair Clinical Lotion 400ml (6x)', 'Dermocosmetics', 74.00, 'PACKUNITS', 'PU-6', 'AMBIENT', TRUE),
                                ('ART-3011', 'Sterile Nitrile Exam Gloves Powder-Free (10x100)', 'Medical Supplies & Devices', 68.50, 'PACKUNITS', 'PU-1000', 'AMBIENT', TRUE),
                                ('ART-3012', 'Digital Infrared Clinical Thermometer Unit (12x)', 'Medical Supplies & Devices', 156.00, 'PACKUNITS', 'PU-12', 'AMBIENT', TRUE),
                                ('ART-4001', 'Extra Virgin Olive Oil Gastronomy Tin 5L (4x)', 'Bulk Dry & Canned Goods', 142.00, 'PACKUNITS', 'PU-4X5L', 'AMBIENT', TRUE),
                                ('ART-4002', 'San Marzano Crushed Tomatoes #10 Can (6x2.5kg)', 'Bulk Dry & Canned Goods', 32.40, 'PACKUNITS', 'PU-6X25', 'AMBIENT', TRUE),
                                ('ART-4003', 'Carnaroli Risotto Rice Catering Sack 10kg', 'Bulk Dry & Canned Goods', 26.50, 'PCS', 'PU-10KG', 'AMBIENT', TRUE),
                                ('ART-4004', 'Unsalted Culinary Butter Block 2.5kg (4x)', 'Chilled Dairy & Meats', 78.00, 'PACKUNITS', 'PU-4X25', 'CHILLED', TRUE),
                                ('ART-4005', 'Dry-Aged Beef Striploin Primal Vac-Pack 4kg', 'Chilled Dairy & Meats', 96.00, 'PCS', 'PU-4KG', 'CHILLED', TRUE),
                                ('ART-4006', 'Grana Padano DOP Wheel Quarter 8kg', 'Chilled Dairy & Meats', 112.00, 'PCS', 'PU-8KG', 'CHILLED', TRUE),
                                ('ART-4007', 'Skin-On French Fries 9mm Catering Case (4x2.5kg)', 'Frozen Foodservice', 22.80, 'PACKUNITS', 'PU-10KG', 'FROZEN', TRUE),
                                ('ART-4008', 'IQF Atlantic Cod Portions 160g (30-Count Case)', 'Frozen Foodservice', 64.50, 'PACKUNITS', 'PU-30', 'FROZEN', TRUE),
                                ('ART-4009', 'IQF Forest Mushroom Medley Foodservice 5x1kg', 'Frozen Foodservice', 38.90, 'PACKUNITS', 'PU-5KG', 'FROZEN', TRUE),
                                ('ART-4010', 'Espresso Vending Roast Beans 6x1kg Case', 'Beverages & Spirits', 84.00, 'PACKUNITS', 'PU-6KG', 'AMBIENT', TRUE),
                                ('ART-4011', 'Still & Sparkling Glass Table Water (24x750ml Pallet)', 'Beverages & Spirits', 29.40, 'PACKUNITS', 'PU-24', 'AMBIENT', TRUE),
                                ('ART-4012', 'Compostable Kraft Takeaway Burger Boxes (500 Case)', 'Packaging & Disposables', 46.00, 'PACKUNITS', 'PU-500', 'AMBIENT', TRUE),
                                ('ART-4013', 'Heavy-Duty Aluminum Catering Foil 450mm x 75m (4x)', 'Packaging & Disposables', 39.20, 'PACKUNITS', 'PU-4', 'AMBIENT', TRUE)
                            ON CONFLICT (sku) DO NOTHING;
                        END IF;
                    END $$;
                    """,
                ]
                for stmt in ddl_statements:
                    await conn.execute(stmt)

                for rp in region_doc.profiles:
                    allowed_cities_json = [c.model_dump() for c in rp.allowed_cities]
                    existing_id = await conn.fetchval(
                        "SELECT id FROM area_profiles WHERE code = $1 OR name = $2 LIMIT 1",
                        rp.code,
                        rp.name,
                    )
                    if existing_id is None:
                        await conn.execute(
                            """
                            INSERT INTO area_profiles (
                                config_version, code, name, locale, country_code, default_city,
                                allowed_cities, postal_code_patterns, default_order_count,
                                max_orders, existing_customer_ratio, default_mode,
                                min_concurrency, max_concurrency, default_concurrency
                            ) VALUES (
                                $1, $2, $3, $4, $5, $6,
                                $7::jsonb, $8::jsonb, $9,
                                $10, $11, $12,
                                $13, $14, $15
                            )
                            """,
                            rp.config_version,
                            rp.code,
                            rp.name,
                            rp.locale,
                            rp.country_code,
                            rp.core_city,
                            allowed_cities_json,
                            rp.postal_code_patterns,
                            rp.default_order_count,
                            rp.max_orders,
                            rp.existing_customer_ratio,
                            rp.default_mode,
                            rp.concurrent_shoppers.min,
                            rp.concurrent_shoppers.max,
                            rp.concurrent_shoppers.default_value,
                        )
                    else:
                        await conn.execute(
                            """
                            UPDATE area_profiles
                            SET config_version = $2,
                                code = $3,
                                name = $4,
                                locale = $5,
                                country_code = $6,
                                default_city = $7,
                                allowed_cities = $8::jsonb,
                                postal_code_patterns = $9::jsonb,
                                default_order_count = $10,
                                max_orders = $11,
                                existing_customer_ratio = $12,
                                default_mode = $13,
                                min_concurrency = $14,
                                max_concurrency = $15,
                                default_concurrency = $16
                            WHERE id = $1
                            """,
                            existing_id,
                            rp.config_version,
                            rp.code,
                            rp.name,
                            rp.locale,
                            rp.country_code,
                            rp.core_city,
                            allowed_cities_json,
                            rp.postal_code_patterns,
                            rp.default_order_count,
                            rp.max_orders,
                            rp.existing_customer_ratio,
                            rp.default_mode,
                            rp.concurrent_shoppers.min,
                            rp.concurrent_shoppers.max,
                            rp.concurrent_shoppers.default_value,
                        )

                for bp in business_doc.profiles:
                    temp_json = [tc.model_dump() for tc in bp.temperature_contribution]
                    existing_bp_id = await conn.fetchval(
                        "SELECT id FROM business_profiles WHERE code = $1 OR name = $2 LIMIT 1",
                        bp.code,
                        bp.name,
                    )
                    if existing_bp_id is None:
                        await conn.execute(
                            """
                            INSERT INTO business_profiles (
                                config_version, code, name, description,
                                isic_division_name, isic_division_code,
                                isic_subdivision_name, isic_subdivision_code,
                                channel_type, article_categories,
                                average_order_lines, outlier_exceed_percentage,
                                temperature_contribution
                            ) VALUES (
                                $1, $2, $3, $4,
                                $5, $6,
                                $7, $8,
                                $9, $10::jsonb,
                                $11, $12,
                                $13::jsonb
                            )
                            """,
                            bp.config_version,
                            bp.code,
                            bp.name,
                            bp.description,
                            bp.profile_type.isic_division_name,
                            bp.profile_type.isic_division_code,
                            bp.profile_type.isic_subdivision_name,
                            bp.profile_type.isic_subdivision_code,
                            bp.profile_type.channel_type,
                            bp.article_categories,
                            bp.average_order_lines,
                            bp.outlier_exceed_percentage,
                            temp_json,
                        )
                    else:
                        await conn.execute(
                            """
                            UPDATE business_profiles
                            SET config_version = $2,
                                code = $3,
                                name = $4,
                                description = $5,
                                isic_division_name = $6,
                                isic_division_code = $7,
                                isic_subdivision_name = $8,
                                isic_subdivision_code = $9,
                                channel_type = $10,
                                article_categories = $11::jsonb,
                                average_order_lines = $12,
                                outlier_exceed_percentage = $13,
                                temperature_contribution = $14::jsonb
                            WHERE id = $1
                            """,
                            existing_bp_id,
                            bp.config_version,
                            bp.code,
                            bp.name,
                            bp.description,
                            bp.profile_type.isic_division_name,
                            bp.profile_type.isic_division_code,
                            bp.profile_type.isic_subdivision_name,
                            bp.profile_type.isic_subdivision_code,
                            bp.profile_type.channel_type,
                            bp.article_categories,
                            bp.average_order_lines,
                            bp.outlier_exceed_percentage,
                            temp_json,
                        )

        self._last_digest = digest
        return True, len(region_doc.profiles), len(business_doc.profiles)
