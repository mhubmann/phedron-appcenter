from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, computed_field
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


class BusinessProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: str
    article_categories: list[str] = Field(default_factory=list)
    average_order_lines: int
    outlier_exceed_percentage: float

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


class SimulationStartRequest(BaseModel):
    area_profile_id: int
    business_profile_id: int | None = None
    target_orders: int = Field(..., ge=1)
    existing_customer_ratio: float = Field(..., ge=0.0, le=1.0)
    concurrency: int = Field(default=5, ge=1)
    mode: Literal["fast", "normal", "slow"] = "normal"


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
    started_at: datetime
    finished_at: datetime | None = None


# ==============================================================================
# External HOST REST Client API v9 DTOs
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
