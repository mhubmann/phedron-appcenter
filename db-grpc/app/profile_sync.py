import hashlib
import json
import os
from pathlib import Path
from typing import Literal
import asyncpg
from pydantic import BaseModel, Field, model_validator
from .config import Settings


class ConcurrencyBoundsConfig(BaseModel):
    min: int = Field(default=1, ge=1)
    max: int = Field(default=10, ge=1)
    default: int = Field(default=5, ge=1)

    @model_validator(mode="after")
    def validate_bounds(self) -> "ConcurrencyBoundsConfig":
        if self.max < self.min:
            raise ValueError(f"concurrent_shoppers.max ({self.max}) must be >= min ({self.min})")
        if not (self.min <= self.default <= self.max):
            raise ValueError(
                f"concurrent_shoppers.default ({self.default}) must be between min ({self.min}) and max ({self.max})"
            )
        return self


class RegionProfileConfig(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    locale: str = Field(..., min_length=2, max_length=16)
    country_code: str = Field(..., min_length=2, max_length=2)
    core_city: str = Field(..., min_length=1, max_length=128)
    allowed_cities: list[str] = Field(default_factory=list)
    postal_code_patterns: list[str] = Field(default_factory=list)
    concurrent_shoppers: ConcurrencyBoundsConfig = Field(default_factory=ConcurrencyBoundsConfig)
    max_orders: int | None = Field(default=None, ge=1)
    default_order_count: int = Field(default=25, ge=1)
    existing_customer_ratio: float = Field(default=0.5, ge=0.0, le=1.0)
    default_mode: Literal["fast", "normal"] = "normal"

    @model_validator(mode="after")
    def validate_region(self) -> "RegionProfileConfig":
        self.country_code = self.country_code.upper()
        if not self.allowed_cities:
            self.allowed_cities = [self.core_city]
        elif self.core_city not in self.allowed_cities:
            self.allowed_cities = [self.core_city, *self.allowed_cities]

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


def _resolve_config_path(configured_path: str, fallback_filename: str) -> Path:
    candidate = Path(configured_path)
    if candidate.is_file():
        return candidate

    app_dir = Path(__file__).resolve().parent.parent
    local_candidate = app_dir / "config" / fallback_filename
    if local_candidate.is_file():
        return local_candidate

    cwd_candidate = Path(os.getcwd()) / "config" / fallback_filename
    if cwd_candidate.is_file():
        return cwd_candidate

    raise FileNotFoundError(
        f"Profile JSON file not found at {configured_path!r} or {str(local_candidate)!r}"
    )


class ProfileSyncManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._last_digest: str | None = None

    def _load_documents(self) -> tuple[RegionProfilesDocument, BusinessProfilesDocument, str]:
        region_path = _resolve_config_path(
            self._settings.REGION_PROFILES_FILE, "region-profiles.json"
        )
        business_path = _resolve_config_path(
            self._settings.BUSINESS_PROFILES_FILE, "business-profiles.json"
        )
        region_raw = region_path.read_text(encoding="utf-8")
        business_raw = business_path.read_text(encoding="utf-8")
        digest = hashlib.sha256(f"{region_raw}\n---\n{business_raw}".encode("utf-8")).hexdigest()

        region_doc = RegionProfilesDocument.model_validate(json.loads(region_raw))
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
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS code VARCHAR(64);",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS allowed_cities JSONB NOT NULL DEFAULT '[]'::jsonb;",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS postal_code_patterns JSONB NOT NULL DEFAULT '[]'::jsonb;",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS min_concurrency INTEGER NOT NULL DEFAULT 1;",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS max_concurrency INTEGER NOT NULL DEFAULT 10;",
                    "ALTER TABLE area_profiles ADD COLUMN IF NOT EXISTS max_orders INTEGER NULL;",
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
                ]
                for stmt in ddl_statements:
                    await conn.execute(stmt)

                for rp in region_doc.profiles:
                    existing_id = await conn.fetchval(
                        "SELECT id FROM area_profiles WHERE code = $1 OR name = $2 LIMIT 1",
                        rp.code,
                        rp.name,
                    )
                    if existing_id is None:
                        await conn.execute(
                            """
                            INSERT INTO area_profiles (
                                code, name, locale, country_code, default_city,
                                allowed_cities, postal_code_patterns, default_order_count,
                                max_orders, existing_customer_ratio, default_mode,
                                min_concurrency, max_concurrency, default_concurrency
                            ) VALUES (
                                $1, $2, $3, $4, $5,
                                $6::jsonb, $7::jsonb, $8,
                                $9, $10, $11,
                                $12, $13, $14
                            )
                            """,
                            rp.code,
                            rp.name,
                            rp.locale,
                            rp.country_code,
                            rp.core_city,
                            rp.allowed_cities,
                            rp.postal_code_patterns,
                            rp.default_order_count,
                            rp.max_orders,
                            rp.existing_customer_ratio,
                            rp.default_mode,
                            rp.concurrent_shoppers.min,
                            rp.concurrent_shoppers.max,
                            rp.concurrent_shoppers.default,
                        )
                    else:
                        await conn.execute(
                            """
                            UPDATE area_profiles
                            SET code = $2,
                                name = $3,
                                locale = $4,
                                country_code = $5,
                                default_city = $6,
                                allowed_cities = $7::jsonb,
                                postal_code_patterns = $8::jsonb,
                                default_order_count = $9,
                                max_orders = $10,
                                existing_customer_ratio = $11,
                                default_mode = $12,
                                min_concurrency = $13,
                                max_concurrency = $14,
                                default_concurrency = $15
                            WHERE id = $1
                            """,
                            existing_id,
                            rp.code,
                            rp.name,
                            rp.locale,
                            rp.country_code,
                            rp.core_city,
                            rp.allowed_cities,
                            rp.postal_code_patterns,
                            rp.default_order_count,
                            rp.max_orders,
                            rp.existing_customer_ratio,
                            rp.default_mode,
                            rp.concurrent_shoppers.min,
                            rp.concurrent_shoppers.max,
                            rp.concurrent_shoppers.default,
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
