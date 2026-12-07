import random
import uuid
from faker import Faker
from .grpc_db_client import DBGrpcClient
from .models import AreaProfileData, CustomerData
from .profile_config import (
    generate_postal_code_from_patterns,
    postal_code_matches_patterns,
)


async def select_or_create_customer(
    db_client: DBGrpcClient,
    profile: AreaProfileData,
    existing_customer_ratio: float,
) -> tuple[CustomerData, bool]:
    """
    Returns (CustomerData, was_reused).
    Enforces strict core-region containment: both reused and newly generated customers
    strictly belong to the region profile's allowed cities, country code, and postal code patterns.
    All PostgreSQL lookups and inserts run over internal gRPC.
    """
    allowed_cities = list(profile.allowed_cities or []) or [profile.default_city]
    postal_patterns = list(profile.postal_code_patterns or [])
    reuse_requested = random.random() < existing_customer_ratio

    if reuse_requested:
        candidates = await db_client.pick_eligible_customers(
            area_profile_id=profile.id,
            country_code=profile.country_code,
            allowed_cities=allowed_cities,
            limit=25,
        )
        for candidate in candidates:
            if postal_code_matches_patterns(candidate.postal_code, postal_patterns):
                return candidate, True

    faker = Faker(profile.locale)
    first_name = faker.first_name()
    last_name = faker.last_name()
    external_customer_no = f"CUST-{profile.country_code}-{uuid.uuid4().hex[:10].upper()}"
    chosen_city = random.choice(allowed_cities)
    chosen_postal = generate_postal_code_from_patterns(
        postal_patterns, faker.postcode()
    )[:32]

    customer = await db_client.create_customer(
        external_customer_no=external_customer_no,
        first_name=first_name,
        last_name=last_name,
        email=f"{first_name.lower()}.{last_name.lower()}.{uuid.uuid4().hex[:4]}@{faker.free_email_domain()}".replace(" ", ""),
        phone=faker.phone_number()[:64],
        street=faker.street_name()[:256],
        house_number=str(faker.building_number())[:32],
        postal_code=chosen_postal,
        city=chosen_city,
        country_code=profile.country_code,
        area_profile_id=profile.id,
    )
    return customer, False
