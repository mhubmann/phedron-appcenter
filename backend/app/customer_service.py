import random
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from faker import Faker
from .grpc_db_client import DBGrpcClient
from .models import (
    AllowedCityData,
    AreaProfileData,
    CustomerAddressData,
    CustomerData,
    GeoLocationData,
)
from .profile_config import (
    generate_postal_code_from_patterns,
    postal_code_matches_patterns,
)

_CUSTOMER_TYPES = ("PRIVATE", "BUSINESS", "GOVERNMENTAL")
_CUSTOMER_TYPE_WEIGHTS = (0.75, 0.20, 0.05)
_CHANNEL_CUSTOMER_WEIGHTS: dict[str, tuple[float, float, float]] = {
    "B2B": (0.05, 0.85, 0.10),
    "B2C": (0.95, 0.04, 0.01),
    "OMNI": _CUSTOMER_TYPE_WEIGHTS,
}
_CUSTOMER_CLASSIFICATIONS = ("AX", "AY", "AZ", "BX", "BY", "BZ", "CX", "CY", "CZ")

_CITY_COORDINATES: dict[str, tuple[float, float]] = {
    "madrid": (40.4168, -3.7038),
    "london": (51.5074, -0.1278),
    "vienna": (48.2082, 16.3738),
    "ciudad de méxico": (19.4326, -99.1332),
    "ciudad de mexico": (19.4326, -99.1332),
    "mexico city": (19.4326, -99.1332),
}

_DELIVERY_INSTRUCTIONS = (
    "Ring bell at the main entrance",
    "Leave parcel with concierge if unattended",
    "Call on arrival at loading bay",
    "Side gate code 2480",
    "",
)


def _ascii_slug(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9._-]", "", ascii_only) or "shopper"


def _sample_geo_location(city: str, fallback_city: str = "") -> GeoLocationData | None:
    center = _CITY_COORDINATES.get(city.strip().lower())
    jitter_lat = 0.035
    jitter_lon = 0.045
    if center is None and fallback_city:
        center = _CITY_COORDINATES.get(fallback_city.strip().lower())
        jitter_lat = 0.11
        jitter_lon = 0.13
    if center is None:
        return None
    lat = round(center[0] + random.uniform(-jitter_lat, jitter_lat), 6)
    lon = round(center[1] + random.uniform(-jitter_lon, jitter_lon), 6)
    return GeoLocationData(latitude=lat, longitude=lon)


def _resolved_city_entries(profile: AreaProfileData) -> list[AllowedCityData]:
    if profile.allowed_cities:
        return list(profile.allowed_cities)
    return [
        AllowedCityData(
            name=profile.default_city,
            postal_code_patterns=list(profile.postal_code_patterns or []),
        )
    ]


def _address_matches_region(
    addr: CustomerAddressData,
    country_code: str,
    city_map: dict[str, list[str]],
    fallback_patterns: list[str],
) -> bool:
    if addr.country.strip().upper() != country_code.strip().upper():
        return False
    city_key = addr.place_name.strip().lower()
    if city_map and city_key not in city_map:
        return False
    city_patterns = city_map.get(city_key) or fallback_patterns
    return postal_code_matches_patterns(addr.postal_code, city_patterns)


@dataclass(slots=True)
class ExistingCustomerPool:
    desired_existing: int
    customers: list[CustomerData] = field(default_factory=list)

    @property
    def available_existing(self) -> int:
        return len(self.customers)

    @property
    def shortfall(self) -> int:
        return max(0, self.desired_existing - len(self.customers))


def _region_matching_context(
    profile: AreaProfileData,
) -> tuple[list[AllowedCityData], list[str], dict[str, list[str]]]:
    city_entries = _resolved_city_entries(profile)
    fallback_patterns = list(profile.postal_code_patterns or [])
    city_pattern_map = {
        c.name.strip().lower(): (list(c.postal_code_patterns) or fallback_patterns)
        for c in city_entries
    }
    return city_entries, fallback_patterns, city_pattern_map


def filter_eligible_customers(
    candidates: list[CustomerData],
    profile: AreaProfileData,
) -> list[CustomerData]:
    """
    Filters candidates strictly to the region profile's AllowedCity + postal patterns
    and deduplicates by customer_no while preserving candidate order.
    """
    _, fallback_patterns, city_pattern_map = _region_matching_context(profile)
    seen: set[str] = set()
    eligible: list[CustomerData] = []
    for candidate in candidates:
        if candidate.customer_no in seen:
            continue
        if any(
            _address_matches_region(
                addr, profile.country_code, city_pattern_map, fallback_patterns
            )
            for addr in candidate.customer_addresses
        ):
            seen.add(candidate.customer_no)
            eligible.append(candidate)
    return eligible


async def build_existing_customer_pool(
    db_client: DBGrpcClient,
    profile: AreaProfileData,
    target_orders: int,
    existing_customer_ratio: float,
) -> ExistingCustomerPool:
    """
    Snapshots unique eligible existing customers already stored in the database
    for a simulation run. If fewer eligible customers exist than requested by
    existing_customer_ratio (including 0 on a fresh database), returns all
    available eligible customers so the simulation engine can fulfill the rest
    with newly generated customers without interruption.
    """
    safe_target = max(0, int(target_orders))
    clamped_ratio = min(1.0, max(0.0, float(existing_customer_ratio)))
    desired_existing = min(safe_target, max(0, int(round(safe_target * clamped_ratio))))
    if desired_existing == 0:
        return ExistingCustomerPool(desired_existing=0, customers=[])

    city_entries, _, _ = _region_matching_context(profile)
    allowed_city_names = [c.name.strip() for c in city_entries if c.name and c.name.strip()]
    if not allowed_city_names:
        return ExistingCustomerPool(desired_existing=desired_existing, customers=[])

    # Over-fetch slightly so postal-pattern filtering still fills desired_existing when available.
    fetch_limit = min(10000, desired_existing + max(25, desired_existing // 4))
    candidates = await db_client.pick_eligible_customers(
        area_profile_id=profile.id,
        country_code=profile.country_code,
        allowed_cities=allowed_city_names,
        limit=fetch_limit,
    )
    eligible = filter_eligible_customers(candidates, profile)
    return ExistingCustomerPool(
        desired_existing=desired_existing,
        customers=eligible[:desired_existing],
    )


async def create_new_customer(
    db_client: DBGrpcClient,
    profile: AreaProfileData,
    channel_type: str | None = None,
) -> CustomerData:
    city_entries, fallback_patterns, _ = _region_matching_context(profile)
    faker = Faker(profile.locale)
    first_name = faker.first_name()[:100]
    last_name = faker.last_name()[:100]
    customer_no = f"CUST-{profile.country_code}-{uuid.uuid4().hex[:10].upper()}"
    chosen_city_entry = random.choice(city_entries)
    chosen_city = chosen_city_entry.name[:100]
    chosen_city_patterns = list(chosen_city_entry.postal_code_patterns) or fallback_patterns
    chosen_postal = generate_postal_code_from_patterns(
        chosen_city_patterns, faker.postcode()
    )[:20]
    type_weights = _CHANNEL_CUSTOMER_WEIGHTS.get(
        (channel_type or "").strip().upper(),
        _CUSTOMER_TYPE_WEIGHTS,
    )
    customer_type = random.choices(_CUSTOMER_TYPES, weights=type_weights, k=1)[0]
    classification = random.choice(_CUSTOMER_CLASSIFICATIONS)

    floor_num = random.randint(1, 6)
    address_detail = (
        f"Floor {floor_num}, Unit {random.choice(['A', 'B', 'C'])}"
        if random.random() < 0.7
        else None
    )
    instructions = random.choice(_DELIVERY_INSTRUCTIONS) or None

    address = CustomerAddressData(
        first_name=first_name,
        last_name=last_name,
        street=faker.street_name()[:150],
        house_no=str(faker.building_number())[:20],
        postal_code=chosen_postal,
        place_name=chosen_city,
        country=profile.country_code[:60],
        geo_location=_sample_geo_location(chosen_city, profile.default_city),
        address_detail=address_detail,
        instructions=instructions,
    )

    email = (
        f"{_ascii_slug(first_name)}.{_ascii_slug(last_name)}.{uuid.uuid4().hex[:4]}@{faker.free_email_domain()}"
    )
    return await db_client.create_customer(
        customer_no=customer_no,
        customer_type=customer_type,
        customer_classification=classification,
        region_profile=[profile.code],
        customer_addresses=[address],
        area_profile_id=profile.id,
        email=email[:256],
        phone=faker.phone_number()[:64],
    )


async def select_or_create_customer(
    db_client: DBGrpcClient,
    profile: AreaProfileData,
    existing_customer_ratio: float,
    channel_type: str | None = None,
) -> tuple[CustomerData, bool]:
    """
    Returns (CustomerData, was_reused).
    Enforces strict core-region containment: both reused and newly generated customers
    strictly belong to one of the region profile's AllowedCity entries and that city's
    specific postal_code_patterns. All PostgreSQL lookups and inserts run over internal gRPC.
    """
    city_entries, _, _ = _region_matching_context(profile)
    allowed_city_names = [c.name.strip() for c in city_entries if c.name and c.name.strip()]
    reuse_requested = random.random() < existing_customer_ratio

    if reuse_requested and allowed_city_names:
        candidates = await db_client.pick_eligible_customers(
            area_profile_id=profile.id,
            country_code=profile.country_code,
            allowed_cities=allowed_city_names,
            limit=25,
        )
        eligible = filter_eligible_customers(candidates, profile)
        if eligible:
            return eligible[0], True

    customer = await create_new_customer(
        db_client=db_client,
        profile=profile,
        channel_type=channel_type,
    )
    return customer, False
