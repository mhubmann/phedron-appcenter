from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(slots=True)
class AllowedCityData:
    name: str
    postal_code_patterns: list[str]


@dataclass(slots=True)
class AreaProfileData:
    id: int
    code: str
    name: str
    locale: str
    country_code: str
    default_city: str
    allowed_cities: list[AllowedCityData]
    postal_code_patterns: list[str]
    default_order_count: int
    max_orders: int | None
    existing_customer_ratio: float
    default_mode: str
    min_concurrency: int
    max_concurrency: int
    default_concurrency: int


@dataclass(slots=True)
class TemperatureContributionData:
    temperature_class: str
    contribution_factor: int


@dataclass(slots=True)
class ProfileTypeData:
    isic_division_name: str = "ISIC_DIVISION_NAME_UNSPECIFIED"
    isic_division_code: int = 0
    isic_subdivision_name: str = ""
    isic_subdivision_code: int = 0
    channel_type: str = "CHANNEL_TYPE_UNSPECIFIED"


@dataclass(slots=True)
class BusinessProfileData:
    id: int
    code: str
    name: str
    description: str
    article_categories: list[str]
    average_order_lines: int
    outlier_exceed_percentage: float
    config_version: str = "1.1"
    profile_type: ProfileTypeData = field(default_factory=ProfileTypeData)
    temperature_contribution: list[TemperatureContributionData] = field(default_factory=list)


@dataclass(slots=True)
class GeoLocationData:
    latitude: float
    longitude: float


@dataclass(slots=True)
class CustomerAddressData:
    first_name: str
    street: str
    house_no: str
    postal_code: str
    place_name: str
    country: str
    id: int | None = None
    last_name: str | None = None
    geo_location: GeoLocationData | None = None
    address_detail: str | None = None
    instructions: str | None = None


@dataclass(slots=True)
class CustomerData:
    id: int
    customer_no: str
    customer_type: str
    customer_classification: str
    region_profile: list[str]
    customer_addresses: list[CustomerAddressData]
    area_profile_id: int
    email: str
    phone: str
    created_at: datetime


@dataclass(slots=True)
class ArticleData:
    id: int
    sku: str
    name: str
    category: str
    price: float
    uom: str
    pack_unit_no: str
    active: bool
    temperature_class: str = "AMBIENT"


@dataclass(slots=True)
class SimulationRunData:
    id: UUID
    area_profile_id: int
    area_profile_name: str | None
    business_profile_id: int | None
    business_profile_name: str | None
    mode: str
    concurrency: int
    existing_customer_ratio: float
    target_orders: int
    average_order_lines: int
    outlier_exceed_percentage: float
    completed_orders: int
    failed_orders: int
    aborted_orders: int
    new_customers_created: int
    existing_customers_reused: int
    timeslot_adjustments: int
    triggered_by: str
    status: str
    event_log: list[dict] = field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime | None = None
    created_by: str = "n/a"
    article_categories: list[str] = field(default_factory=list)
    temperature_contribution: list[TemperatureContributionData] = field(default_factory=list)
