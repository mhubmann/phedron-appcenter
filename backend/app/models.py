from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass(slots=True)
class AreaProfileData:
    id: int
    code: str
    name: str
    locale: str
    country_code: str
    default_city: str
    allowed_cities: list[str]
    postal_code_patterns: list[str]
    default_order_count: int
    max_orders: int | None
    existing_customer_ratio: float
    default_mode: str
    min_concurrency: int
    max_concurrency: int
    default_concurrency: int


@dataclass(slots=True)
class BusinessProfileData:
    id: int
    code: str
    name: str
    description: str
    article_categories: list[str]
    average_order_lines: int
    outlier_exceed_percentage: float


@dataclass(slots=True)
class CustomerData:
    id: int
    external_customer_no: str
    first_name: str
    last_name: str
    email: str
    phone: str
    street: str
    house_number: str
    postal_code: str
    city: str
    country_code: str
    area_profile_id: int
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
