from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator
from .profile_config import compute_max_outlier_lines


# ==============================================================================
# Management API Schemas
# ==============================================================================
class AllowedCityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    postal_code_patterns: list[str] = Field(default_factory=list)


class AreaProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    locale: str
    country_code: str
    default_city: str
    allowed_cities: list[AllowedCityOut] = Field(default_factory=list)
    postal_code_patterns: list[str] = Field(default_factory=list)
    default_order_count: int
    max_orders: int | None = None
    existing_customer_ratio: float
    default_mode: Literal["fast", "normal", "slow"]
    min_concurrency: int
    max_concurrency: int
    default_concurrency: int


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


class ProfileTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    isic_division_name: IsicDivisionNameLiteral = "ISIC_DIVISION_NAME_UNSPECIFIED"
    isic_division_code: int = 0
    isic_subdivision_name: str = ""
    isic_subdivision_code: int = 0
    channel_type: ChannelTypeLiteral = "CHANNEL_TYPE_UNSPECIFIED"


class TemperatureContributionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    temperature_class: TemperatureClassLiteral
    contribution_factor: int = Field(..., ge=1, le=100)


class BusinessProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str
    profile_type: ProfileTypeOut = Field(default_factory=ProfileTypeOut)
    article_categories: list[str] = Field(default_factory=list)
    average_order_lines: int
    outlier_exceed_percentage: float
    config_version: str = "1.1"
    temperature_contribution: list[TemperatureContributionOut] = Field(default_factory=list)

    @computed_field
    @property
    def max_outlier_order_lines(self) -> int:
        return compute_max_outlier_lines(
            self.average_order_lines, self.outlier_exceed_percentage
        )


class ArticleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    name: str
    category: str
    price: float
    uom: str
    pack_unit_no: str
    active: bool
    temperature_class: TemperatureClassLiteral = "AMBIENT"


CustomerTypeLiteral = Literal["PRIVATE", "BUSINESS", "GOVERNMENTAL"]
CustomerClassificationLiteral = Literal[
    "AX", "AY", "AZ", "BX", "BY", "BZ", "CX", "CY", "CZ"
]


class GeoLocationSchema(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)


class CustomerAddressSchema(BaseModel):
    firstName: str = Field(..., min_length=1, max_length=100)
    lastName: str | None = Field(default=None, max_length=100)
    street: str = Field(..., min_length=1, max_length=150)
    houseNo: str = Field(..., min_length=1, max_length=20)
    postalCode: str = Field(..., min_length=1, max_length=20)
    placeName: str = Field(..., min_length=1, max_length=100)
    country: str = Field(..., min_length=1, max_length=60)
    geoLocation: GeoLocationSchema | None = None
    addressDetail: str | None = Field(default=None, max_length=255)
    instructions: str | None = Field(default=None, max_length=255)


class CustomerCreateRequest(BaseModel):
    customerNo: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    customerType: CustomerTypeLiteral
    customerClassification: CustomerClassificationLiteral
    regionProfile: list[str] | None = Field(default=None, min_length=1)
    customerAddresses: list[CustomerAddressSchema] = Field(default_factory=list)


class CustomerOut(BaseModel):
    id: int
    customerNo: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    customerType: CustomerTypeLiteral
    customerClassification: CustomerClassificationLiteral
    regionProfile: list[str] | None = None
    customerAddresses: list[CustomerAddressSchema] = Field(default_factory=list)
    areaProfileId: int
    email: str = ""
    phone: str = ""
    createdAt: datetime


CollisionPolicyLiteral = Literal["unspecified", "queue", "single_winner"]


class SimulationStartRequest(BaseModel):
    area_profile_id: int
    business_profile_id: int | None = None
    target_orders: int = Field(..., ge=1)
    existing_customer_ratio: float = Field(..., ge=0.0, le=1.0)
    concurrency: int = Field(default=5, ge=1)
    mode: Literal["fast", "normal", "slow"] = "normal"
    article_categories: list[str] | None = None
    average_order_lines: int | None = Field(default=None, ge=1)
    outlier_exceed_percentage: float | None = Field(default=None, ge=0.0)
    temperature_contribution: list[TemperatureContributionOut] | None = None
    collision_policy: CollisionPolicyLiteral = "unspecified"
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$",
    )
    lock_timeout_seconds: float | None = Field(default=None, ge=0.5, le=120.0)

    @model_validator(mode="after")
    def validate_extended_options(self) -> "SimulationStartRequest":
        if self.article_categories is not None and len(self.article_categories) == 0:
            raise ValueError("At least one article category must be enabled.")
        if self.temperature_contribution is not None:
            seen: set[str] = set()
            total = 0
            for item in self.temperature_contribution:
                if item.temperature_class in seen:
                    raise ValueError(
                        f"Duplicate temperature_class '{item.temperature_class}' in temperature_contribution."
                    )
                seen.add(item.temperature_class)
                total += item.contribution_factor
            if total > 100:
                raise ValueError(
                    f"Sum of enabled temperature_contribution factors ({total}) must not exceed 100."
                )
        return self


class SimulationEventEntry(BaseModel):
    timestamp: str
    shopper_id: int
    customer_no: str
    reservation_no: str | None = None
    action: str
    reason: str
    detail: str


class SimulationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    area_profile_id: int
    area_profile_name: str | None = None
    business_profile_id: int | None = None
    business_profile_name: str | None = None
    mode: Literal["fast", "normal", "slow"]
    concurrency: int
    existing_customer_ratio: float
    target_orders: int
    average_order_lines: int = 12
    outlier_exceed_percentage: float = 10.0
    completed_orders: int
    failed_orders: int
    aborted_orders: int
    new_customers_created: int
    existing_customers_reused: int
    timeslot_adjustments: int
    triggered_by: str
    status: str
    event_log: list[SimulationEventEntry] = Field(default_factory=list)
    created_at: datetime
    created_by: str = "n/a"
    article_categories: list[str] = Field(default_factory=list)
    temperature_contribution: list[TemperatureContributionOut] = Field(default_factory=list)
    queue_position: int | None = None
    collision_policy: CollisionPolicyLiteral | None = None
    deduplicated: bool = False
    started_at: datetime
    finished_at: datetime | None = None


# ==============================================================================
# External OMS Gateway DTOs
# ==============================================================================
class OMSTimeSlot(BaseModel):
    regionTimeSlotNo: str
    timeSlotFrom: str | None = None
    timeSlotTo: str | None = None


class OMSTimeSlotCapacity(BaseModel):
    regionTimeSlotNo: str
    fleetNo: str
    siteNo: str
    timeSlotFrom: str
    timeSlotTo: str
    utilization: float | None = None
    available: bool


class OMSOrderLinePlanningResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    customerOrderLineNo: str | None = None
    reason: str | None = None


class OMSCustomerOrderPlanningResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    clientNo: str
    reason: str
    orderLineResponses: list[OMSOrderLinePlanningResponse] = Field(default_factory=list)
    customerOrderNo: str | None = None
    reservationNo: str | None = None
    alternativeTimeSlots: list[OMSTimeSlotCapacity] = Field(default_factory=list)
    reservationValidUntil: str | None = None
    errorInformation: str | None = None


class OMSCustomerOrderPlanningConfirmResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    clientNo: str | None = None
    reason: str
    customerOrderNo: str | None = None
    reservationNo: str | None = None
    errorInformation: str | None = None


class OMSReservationAbortResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    clientNo: str | None = None
    reason: str
    errorInformation: str | None = None


# ==============================================================================
# Admin Database Operations Schemas
# ==============================================================================
class AdminTableStatsOut(BaseModel):
    table_name: str
    table_kind: Literal["master", "operational"]
    row_count: int
    reorg_eligible_count: int
    size_bytes: int


class AdminDbStatusOut(BaseModel):
    is_virgin: bool
    confirmation_keyword: str
    articles_ingest_source: str
    articles_ingest_count: int
    retention_days: int
    cutoff_at: datetime
    tables: list[AdminTableStatsOut] = Field(default_factory=list)


class AdminDbInitRequest(BaseModel):
    force_reinit: bool = False
    confirmation_keyword: str = Field(default="", max_length=128)


class AdminDbInitOut(BaseModel):
    was_virgin: bool
    articles_loaded: int
    area_profiles_synced: int
    business_profiles_synced: int
    cleared_articles: int
    cleared_customers: int
    cleared_customer_addresses: int
    cleared_simulation_runs: int
    tables: list[AdminTableStatsOut] = Field(default_factory=list)


class AdminDbReorgRequest(BaseModel):
    retention_days: int = Field(default=30, ge=0, le=3650)


class AdminDbReorgOut(BaseModel):
    retention_days: int
    cutoff_at: datetime
    deleted_simulation_runs: int
    deleted_customers: int
    deleted_customer_addresses: int
    vacuumed: bool
    tables: list[AdminTableStatsOut] = Field(default_factory=list)
