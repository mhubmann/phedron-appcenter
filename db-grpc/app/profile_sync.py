import hashlib
import json
import os
from pathlib import Path
from typing import Any, Literal
import asyncpg
from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator
from .config import Settings

DeliveryModeLiteral = Literal["fast", "normal", "slow"]

_DELIVERY_MODE_ALIASES: dict[str, DeliveryModeLiteral] = {
    "fast": "fast",
    "delivery_mode_fast": "fast",
    "normal": "normal",
    "delivery_mode_normal": "normal",
    "slow": "slow",
    "delivery_mode_slow": "slow",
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


class BusinessProfileConfig(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    description: str = ""
    article_categories: list[str] = Field(..., min_length=1)
    average_order_lines: int = Field(..., ge=1)
    outlier_exceed_percentage: float = Field(default=10.0, ge=0.0, le=500.0)


class BusinessProfilesDocument(BaseModel):
    version: str = "1.0"
    profiles: list[BusinessProfileConfig] = Field(..., min_length=1)


def _resolve_existing_path(configured_path: str, fallback_name: str) -> Path | None:
    if configured_path:
        candidate = Path(configured_path)
        if candidate.exists():
            return candidate

    app_dir = Path(__file__).resolve().parent.parent
    local_candidate = app_dir / "config" / fallback_name
    if local_candidate.exists():
        return local_candidate

    cwd_candidate = Path(os.getcwd()) / "config" / fallback_name
    if cwd_candidate.exists():
        return cwd_candidate

    return None


def _collect_dir_json_files(dir_path: Path) -> list[Path]:
    base = dir_path.resolve()
    files: list[Path] = []
    for entry in sorted(base.glob("*.json")):
        resolved = entry.resolve()
        if resolved.is_file() and (resolved.parent == base or str(resolved).startswith(str(base) + os.sep)):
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


class ProfileSyncManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._last_digest: str | None = None

    def _collect_region_sources(self) -> list[tuple[Path, bool]]:
        """
        Returns list of (json_file_path, is_override_layer).
        Supports:
        1. REGION_PROFILES_DIR: directory containing per-region or small-batch *.json files.
        2. REGION_PROFILES_FILE: single JSON array/object file, directory, or comma-separated list.
        3. Optional sibling `regions/*.json` folder alongside REGION_PROFILES_FILE (overrides/extends).
        """
        sources: list[tuple[Path, bool]] = []

        if self._settings.REGION_PROFILES_DIR.strip():
            dir_candidate = _resolve_existing_path(self._settings.REGION_PROFILES_DIR.strip(), "regions")
            if dir_candidate is None or not dir_candidate.is_dir():
                raise FileNotFoundError(
                    f"REGION_PROFILES_DIR not found or not a directory: {self._settings.REGION_PROFILES_DIR!r}"
                )
            for jf in _collect_dir_json_files(dir_candidate):
                sources.append((jf, False))
            if not sources:
                raise FileNotFoundError(f"No *.json region config files found in {dir_candidate}")
            return sources

        entries = [p.strip() for p in self._settings.REGION_PROFILES_FILE.split(",") if p.strip()]
        first_file_parent: Path | None = None
        first_file_name: str | None = None
        for entry in entries:
            fallback_name = Path(entry).name or "regions"
            resolved = _resolve_existing_path(entry, fallback_name)
            if resolved is None:
                raise FileNotFoundError(f"Region profile path not found: {entry!r}")
            if resolved.is_dir():
                for jf in _collect_dir_json_files(resolved):
                    sources.append((jf, False))
            else:
                if first_file_parent is None:
                    first_file_parent = resolved.parent
                    first_file_name = resolved.name
                sources.append((resolved, False))

        if first_file_parent is not None and first_file_name == "region-profiles.json":
            sibling_regions = first_file_parent / "regions"
            if sibling_regions.is_dir():
                for jf in _collect_dir_json_files(sibling_regions):
                    sources.append((jf, True))

        if not sources:
            raise FileNotFoundError("No region profile JSON files could be resolved.")
        return sources

    def _load_documents(self) -> tuple[RegionProfilesDocument, BusinessProfilesDocument, str]:
        region_sources = self._collect_region_sources()
        business_path = _resolve_existing_path(
            self._settings.BUSINESS_PROFILES_FILE, "business-profiles.json"
        )
        if business_path is None or not business_path.is_file():
            raise FileNotFoundError(
                f"Business profiles JSON file not found at {self._settings.BUSINESS_PROFILES_FILE!r}"
            )

        hasher = hashlib.sha256()
        merged_by_code: dict[str, RegionProfileConfig] = {}
        seen_in_primary: set[str] = set()
        seen_in_override: set[str] = set()
        doc_version = "1.0"

        for src_path, is_override in region_sources:
            raw_text = src_path.read_text(encoding="utf-8")
            hasher.update(str(src_path).encode("utf-8"))
            hasher.update(b"\n")
            hasher.update(raw_text.encode("utf-8"))
            hasher.update(b"\n---\n")

            file_version, file_profiles = _parse_region_json_file(src_path)
            if file_version:
                doc_version = file_version

            for prof in file_profiles:
                code_key = prof.code.lower()
                if is_override:
                    if code_key in seen_in_override:
                        raise ValueError(
                            f"Duplicate region code {prof.code!r} found across separate region files in {src_path.parent}"
                        )
                    seen_in_override.add(code_key)
                else:
                    if code_key in seen_in_primary:
                        raise ValueError(
                            f"Duplicate region code {prof.code!r} found in {src_path}"
                        )
                    seen_in_primary.add(code_key)
                merged_by_code[code_key] = prof

        business_raw = business_path.read_text(encoding="utf-8")
        hasher.update(business_raw.encode("utf-8"))
        digest = hasher.hexdigest()

        region_doc = RegionProfilesDocument(
            version=doc_version,
            profiles=list(merged_by_code.values()),
        )
        business_doc = BusinessProfilesDocument.model_validate(json.loads(business_raw))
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
                        code VARCHAR(64) NOT NULL UNIQUE,
                        name VARCHAR(100) NOT NULL UNIQUE,
                        description TEXT NOT NULL DEFAULT '',
                        article_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
                        average_order_lines INTEGER NOT NULL CHECK (average_order_lines >= 1),
                        outlier_exceed_percentage NUMERIC(6, 2) NOT NULL DEFAULT 10.00 CHECK (outlier_exceed_percentage >= 0),
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """,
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
                    existing_bp_id = await conn.fetchval(
                        "SELECT id FROM business_profiles WHERE code = $1 OR name = $2 LIMIT 1",
                        bp.code,
                        bp.name,
                    )
                    if existing_bp_id is None:
                        await conn.execute(
                            """
                            INSERT INTO business_profiles (
                                code, name, description, article_categories,
                                average_order_lines, outlier_exceed_percentage
                            ) VALUES ($1, $2, $3, $4::jsonb, $5, $6)
                            """,
                            bp.code,
                            bp.name,
                            bp.description,
                            bp.article_categories,
                            bp.average_order_lines,
                            bp.outlier_exceed_percentage,
                        )
                    else:
                        await conn.execute(
                            """
                            UPDATE business_profiles
                            SET code = $2,
                                name = $3,
                                description = $4,
                                article_categories = $5::jsonb,
                                average_order_lines = $6,
                                outlier_exceed_percentage = $7
                            WHERE id = $1
                            """,
                            existing_bp_id,
                            bp.code,
                            bp.name,
                            bp.description,
                            bp.article_categories,
                            bp.average_order_lines,
                            bp.outlier_exceed_percentage,
                        )

        self._last_digest = digest
        return True, len(region_doc.profiles), len(business_doc.profiles)
