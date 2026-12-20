import asyncio
import json
import logging
import re
import signal
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID
import asyncpg
import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from .config import Settings, get_settings
from .logging_config import configure_ndjson_logging
from .generated import (
    business_profile_pb2,
    phedron_db_pb2,
    phedron_db_pb2_grpc,
    region_profile_pb2,
    region_profile_pb2_grpc,
)
from .profile_sync import ProfileSyncManager, RegionProfileConfig, load_articles_ingest

DB_INIT_CONFIRMATION_KEYWORD = "REINIT-DATABASE"

logger = logging.getLogger("phedron.db_grpc.server")


_CUSTOMER_NO_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_CUSTOMER_TYPE_TO_PROTO = {
    "PRIVATE": phedron_db_pb2.PRIVATE,
    "BUSINESS": phedron_db_pb2.BUSINESS,
    "GOVERNMENTAL": phedron_db_pb2.GOVERNMENTAL,
}
_PROTO_TO_CUSTOMER_TYPE = {v: k for k, v in _CUSTOMER_TYPE_TO_PROTO.items()}

_CLASSIFICATION_TO_PROTO = {
    "AX": phedron_db_pb2.AX,
    "AY": phedron_db_pb2.AY,
    "AZ": phedron_db_pb2.AZ,
    "BX": phedron_db_pb2.BX,
    "BY": phedron_db_pb2.BY,
    "BZ": phedron_db_pb2.BZ,
    "CX": phedron_db_pb2.CX,
    "CY": phedron_db_pb2.CY,
    "CZ": phedron_db_pb2.CZ,
}
_PROTO_TO_CLASSIFICATION = {v: k for k, v in _CLASSIFICATION_TO_PROTO.items()}


async def _init_asyncpg_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec(
        "jsonb",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
    )


_DELIVERY_MODE_TO_PROTO = {
    "normal": region_profile_pb2.DELIVERY_MODE_NORMAL,
    "fast": region_profile_pb2.DELIVERY_MODE_FAST,
    "slow": region_profile_pb2.DELIVERY_MODE_SLOW,
}
_PROTO_TO_DELIVERY_MODE = {
    region_profile_pb2.DELIVERY_MODE_NORMAL: "normal",
    region_profile_pb2.DELIVERY_MODE_FAST: "fast",
    region_profile_pb2.DELIVERY_MODE_SLOW: "slow",
}

_TEMP_CLASS_TO_PROTO = {
    "AMBIENT": business_profile_pb2.AMBIENT,
    "CHILLED": business_profile_pb2.CHILLED,
    "FROZEN": business_profile_pb2.FROZEN,
    "CONTROLLED_ROOM": business_profile_pb2.CONTROLLED_ROOM,
    "DEEP_FROZEN": business_profile_pb2.DEEP_FROZEN,
}
_PROTO_TO_TEMP_CLASS = {v: k for k, v in _TEMP_CLASS_TO_PROTO.items()}

_ISIC_DIVISION_TO_PROTO = {
    "ISIC_DIVISION_NAME_UNSPECIFIED": business_profile_pb2.ISIC_DIVISION_NAME_UNSPECIFIED,
    "RETAIL": business_profile_pb2.RETAIL,
    "WHOLESALE": business_profile_pb2.WHOLESALE,
}

_CHANNEL_TYPE_TO_PROTO = {
    "CHANNEL_TYPE_UNSPECIFIED": business_profile_pb2.CHANNEL_TYPE_UNSPECIFIED,
    "B2B": business_profile_pb2.B2B,
    "B2C": business_profile_pb2.B2C,
    "OMNI": business_profile_pb2.OMNI,
}


def _normalize_allowed_cities(row: asyncpg.Record) -> list[region_profile_pb2.AllowedCity]:
    fallback_patterns = list(row["postal_code_patterns"] or [])
    raw_cities = list(row["allowed_cities"] or [])
    result: list[region_profile_pb2.AllowedCity] = []
    for entry in raw_cities:
        if isinstance(entry, dict):
            name = str(entry.get("name") or row["default_city"])
            patterns = list(entry.get("postal_code_patterns") or fallback_patterns)
        else:
            name = str(entry)
            patterns = list(fallback_patterns)
        result.append(
            region_profile_pb2.AllowedCity(
                name=name,
                postal_code_patterns=patterns,
            )
        )
    if not result:
        result.append(
            region_profile_pb2.AllowedCity(
                name=row["default_city"],
                postal_code_patterns=fallback_patterns,
            )
        )
    return result


def _to_area_profile_msg(row: asyncpg.Record) -> phedron_db_pb2.AreaProfileMessage:
    city_msgs = _normalize_allowed_cities(row)
    seen_pat: set[str] = set()
    flattened_patterns: list[str] = []
    for cm in city_msgs:
        for pat in cm.postal_code_patterns:
            if pat not in seen_pat:
                seen_pat.add(pat)
                flattened_patterns.append(pat)

    return phedron_db_pb2.AreaProfileMessage(
        id=row["id"],
        code=row["code"],
        name=row["name"],
        locale=row["locale"],
        country_code=row["country_code"],
        default_city=row["default_city"],
        allowed_cities=city_msgs,
        postal_code_patterns=flattened_patterns,
        default_order_count=row["default_order_count"],
        has_max_orders=row["max_orders"] is not None,
        max_orders=int(row["max_orders"]) if row["max_orders"] is not None else 0,
        existing_customer_ratio=float(row["existing_customer_ratio"]),
        default_mode=row["default_mode"],
        min_concurrency=row["min_concurrency"],
        max_concurrency=row["max_concurrency"],
        default_concurrency=row["default_concurrency"],
    )


def _to_contract_region_profile_msg(row: asyncpg.Record) -> region_profile_pb2.RegionProfile:
    kwargs: dict[str, object] = {
        "code": row["code"],
        "name": row["name"],
        "locale": row["locale"],
        "country_code": row["country_code"],
        "core_city": row["default_city"],
        "allowed_cities": _normalize_allowed_cities(row),
        "concurrent_shoppers": region_profile_pb2.ConcurrentShoppers(
            min=row["min_concurrency"],
            max=row["max_concurrency"],
            default_value=row["default_concurrency"],
        ),
        "default_order_count": row["default_order_count"],
        "existing_customer_ratio": float(row["existing_customer_ratio"]),
        "default_mode": _DELIVERY_MODE_TO_PROTO.get(
            row["default_mode"], region_profile_pb2.DELIVERY_MODE_NORMAL
        ),
    }
    if row["max_orders"] is not None:
        kwargs["max_orders"] = int(row["max_orders"])
    return region_profile_pb2.RegionProfile(**kwargs)


def _to_business_profile_msg(row: asyncpg.Record) -> phedron_db_pb2.BusinessProfileMessage:
    contributions = []
    for entry in list(row.get("temperature_contribution") or []):
        if not isinstance(entry, dict):
            continue
        tc_key = str(entry.get("temperature_class") or "").strip().upper()
        proto_tc = _TEMP_CLASS_TO_PROTO.get(tc_key)
        if proto_tc is None:
            continue
        factor = int(entry.get("contribution_factor") or 0)
        if factor < 1:
            continue
        contributions.append(
            business_profile_pb2.TemperatureContribution(
                temperature_class=proto_tc,
                contribution_factor=min(100, factor),
            )
        )

    div_key = str(row.get("isic_division_name") or "ISIC_DIVISION_NAME_UNSPECIFIED").strip().upper()
    ch_key = str(row.get("channel_type") or "CHANNEL_TYPE_UNSPECIFIED").strip().upper()
    profile_type_msg = business_profile_pb2.ProfileType(
        isic_division_name=_ISIC_DIVISION_TO_PROTO.get(
            div_key, business_profile_pb2.ISIC_DIVISION_NAME_UNSPECIFIED
        ),
        isic_division_code=int(row.get("isic_division_code") or 0),
        isic_subdivision_name=str(row.get("isic_subdivision_name") or ""),
        isic_subdivision_code=int(row.get("isic_subdivision_code") or 0),
        channel_type=_CHANNEL_TYPE_TO_PROTO.get(
            ch_key, business_profile_pb2.CHANNEL_TYPE_UNSPECIFIED
        ),
    )

    return phedron_db_pb2.BusinessProfileMessage(
        id=row["id"],
        code=row["code"],
        name=row["name"],
        description=row["description"] or "",
        article_categories=list(row["article_categories"] or []),
        average_order_lines=row["average_order_lines"],
        outlier_exceed_percentage=float(row["outlier_exceed_percentage"]),
        config_version=str(row.get("config_version") or "1.1"),
        temperature_contribution=contributions,
        profile_type=profile_type_msg,
    )


def _to_customer_address_msg(row: asyncpg.Record) -> phedron_db_pb2.CustomerAddressMessage:
    has_geo = row["latitude"] is not None and row["longitude"] is not None
    return phedron_db_pb2.CustomerAddressMessage(
        id=row["id"],
        first_name=row["first_name"],
        last_name=row["last_name"] or "",
        street=row["street"],
        house_no=row["house_no"],
        postal_code=row["postal_code"],
        place_name=row["place_name"],
        country=row["country"],
        has_geo_location=has_geo,
        geo_location=phedron_db_pb2.GeoLocationMessage(
            latitude=float(row["latitude"]) if has_geo else 0.0,
            longitude=float(row["longitude"]) if has_geo else 0.0,
        ),
        address_detail=row["address_detail"] or "",
        instructions=row["instructions"] or "",
    )


def _to_customer_msg(
    row: asyncpg.Record, address_rows: list[asyncpg.Record]
) -> phedron_db_pb2.CustomerMessage:
    created = row["created_at"]
    created_iso = created.isoformat() if hasattr(created, "isoformat") else str(created)
    return phedron_db_pb2.CustomerMessage(
        id=row["id"],
        customer_no=row["customer_no"],
        customer_type=_CUSTOMER_TYPE_TO_PROTO.get(
            row["customer_type"], phedron_db_pb2.PRIVATE
        ),
        customer_classification=_CLASSIFICATION_TO_PROTO.get(
            row["customer_classification"], phedron_db_pb2.BX
        ),
        region_profile=list(row["region_profiles"] or []),
        customer_addresses=[_to_customer_address_msg(addr) for addr in address_rows],
        area_profile_id=row["area_profile_id"],
        email=row["email"] or "",
        phone=row["phone"] or "",
        created_at=created_iso,
    )


async def _fetch_addresses_map(
    conn: asyncpg.Connection, customer_ids: list[int]
) -> dict[int, list[asyncpg.Record]]:
    if not customer_ids:
        return {}
    rows = await conn.fetch(
        """
        SELECT * FROM customer_addresses
        WHERE customer_id = ANY($1::bigint[])
        ORDER BY id ASC
        """,
        customer_ids,
    )
    grouped: dict[int, list[asyncpg.Record]] = {}
    for row in rows:
        grouped.setdefault(int(row["customer_id"]), []).append(row)
    return grouped


def _sanitize_created_by(value: object) -> str:
    raw = str(value).strip() if value is not None else ""
    if not raw:
        return "n/a"
    return raw[:128]


def _to_temp_contributions_proto(
    raw_items: object,
) -> list[business_profile_pb2.TemperatureContribution]:
    contributions: list[business_profile_pb2.TemperatureContribution] = []
    if not isinstance(raw_items, list):
        return contributions
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        tc_key = str(entry.get("temperature_class") or "").strip().upper()
        proto_tc = _TEMP_CLASS_TO_PROTO.get(tc_key)
        if proto_tc is None:
            continue
        factor = int(entry.get("contribution_factor") or 0)
        if factor < 1:
            continue
        contributions.append(
            business_profile_pb2.TemperatureContribution(
                temperature_class=proto_tc,
                contribution_factor=min(100, factor),
            )
        )
    return contributions


def _to_simulation_run_msg(row: asyncpg.Record) -> phedron_db_pb2.SimulationRunMessage:
    started = row["started_at"]
    started_iso = started.isoformat() if hasattr(started, "isoformat") else str(started)
    created = row.get("created_at") if "created_at" in row.keys() else started
    if created is None:
        created = started
    created_iso = created.isoformat() if hasattr(created, "isoformat") else str(created)
    finished = row["finished_at"]
    finished_iso = finished.isoformat() if finished is not None and hasattr(finished, "isoformat") else ""
    raw_categories = row.get("article_categories") if "article_categories" in row.keys() else []
    categories = [str(c) for c in (raw_categories or [])]
    raw_temp = (
        row.get("temperature_contribution")
        if "temperature_contribution" in row.keys()
        else []
    )
    created_by = _sanitize_created_by(
        row.get("created_by") if "created_by" in row.keys() else "n/a"
    )

    events = [
        phedron_db_pb2.SimulationEventMessage(
            timestamp=str(ev.get("timestamp", "")),
            shopper_id=int(ev.get("shopper_id", 0)),
            customer_no=str(ev.get("customer_no", "")),
            has_reservation_no=ev.get("reservation_no") is not None,
            reservation_no=str(ev.get("reservation_no") or ""),
            action=str(ev.get("action", "")),
            reason=str(ev.get("reason", "")),
            detail=str(ev.get("detail", "")),
        )
        for ev in (row["event_log"] or [])
    ]

    return phedron_db_pb2.SimulationRunMessage(
        id=str(row["id"]),
        area_profile_id=row["area_profile_id"],
        area_profile_name=row.get("area_profile_name") or "",
        has_business_profile_id=row["business_profile_id"] is not None,
        business_profile_id=int(row["business_profile_id"]) if row["business_profile_id"] is not None else 0,
        business_profile_name=row.get("business_profile_name") or "",
        mode=row["mode"],
        concurrency=row["concurrency"],
        existing_customer_ratio=float(row["existing_customer_ratio"]),
        target_orders=row["target_orders"],
        average_order_lines=row["average_order_lines"],
        outlier_exceed_percentage=float(row["outlier_exceed_percentage"]),
        completed_orders=row["completed_orders"],
        failed_orders=row["failed_orders"],
        aborted_orders=row["aborted_orders"],
        new_customers_created=row["new_customers_created"],
        existing_customers_reused=row["existing_customers_reused"],
        timeslot_adjustments=row["timeslot_adjustments"],
        triggered_by=row["triggered_by"],
        status=row["status"],
        event_log=events,
        started_at=started_iso,
        has_finished_at=finished is not None,
        finished_at=finished_iso,
        created_at=created_iso,
        created_by=created_by,
        article_categories=categories,
        temperature_contribution=_to_temp_contributions_proto(raw_temp),
    )


_DB_TABLE_DEFINITIONS: tuple[tuple[str, str], ...] = (
    ("area_profiles", "master"),
    ("business_profiles", "master"),
    ("articles", "master"),
    ("customers", "operational"),
    ("customer_addresses", "operational"),
    ("simulation_runs", "operational"),
)


async def _collect_table_stats(
    conn: asyncpg.Connection, cutoff_at: datetime
) -> list[phedron_db_pb2.TableStatsMessage]:
    row_counts = {
        "area_profiles": int(await conn.fetchval("SELECT COUNT(*) FROM area_profiles") or 0),
        "business_profiles": int(await conn.fetchval("SELECT COUNT(*) FROM business_profiles") or 0),
        "articles": int(await conn.fetchval("SELECT COUNT(*) FROM articles") or 0),
        "customers": int(await conn.fetchval("SELECT COUNT(*) FROM customers") or 0),
        "customer_addresses": int(
            await conn.fetchval("SELECT COUNT(*) FROM customer_addresses") or 0
        ),
        "simulation_runs": int(await conn.fetchval("SELECT COUNT(*) FROM simulation_runs") or 0),
    }
    eligible_counts = {
        "area_profiles": 0,
        "business_profiles": 0,
        "articles": 0,
        "customers": int(
            await conn.fetchval("SELECT COUNT(*) FROM customers WHERE created_at < $1", cutoff_at)
            or 0
        ),
        "customer_addresses": int(
            await conn.fetchval(
                """
                SELECT COUNT(*) FROM customer_addresses ca
                JOIN customers c ON c.id = ca.customer_id
                WHERE c.created_at < $1
                """,
                cutoff_at,
            )
            or 0
        ),
        "simulation_runs": int(
            await conn.fetchval(
                """
                SELECT COUNT(*) FROM simulation_runs
                WHERE status NOT IN ('queued', 'running')
                  AND COALESCE(finished_at, started_at) < $1
                """,
                cutoff_at,
            )
            or 0
        ),
    }

    stats: list[phedron_db_pb2.TableStatsMessage] = []
    for table_name, table_kind in _DB_TABLE_DEFINITIONS:
        size_bytes = int(
            await conn.fetchval(
                "SELECT CASE WHEN to_regclass($1) IS NOT NULL THEN pg_total_relation_size(to_regclass($1)) ELSE 0 END",
                table_name,
            )
            or 0
        )
        stats.append(
            phedron_db_pb2.TableStatsMessage(
                table_name=table_name,
                table_kind=table_kind,
                row_count=row_counts[table_name],
                reorg_eligible_count=eligible_counts[table_name],
                size_bytes=size_bytes,
            )
        )
    return stats


class PhedronDatabaseServicer(phedron_db_pb2_grpc.PhedronDatabaseServiceServicer):
    def __init__(
        self, pool: asyncpg.Pool, sync_manager: ProfileSyncManager, settings: Settings
    ) -> None:
        self._pool = pool
        self._sync_manager = sync_manager
        self._settings = settings

    async def HealthCheck(self, request, context):
        async with self._pool.acquire() as conn:
            val = await conn.fetchval("SELECT 1")
        return phedron_db_pb2.HealthCheckResponse(
            ok=val == 1,
            postgres_status="ready" if val == 1 else "degraded",
            pool_size=self._pool.get_size(),
        )

    async def SyncProfiles(self, request, context):
        synced, area_count, bp_count = await self._sync_manager.ensure_schema_and_sync(
            self._pool, force=request.force
        )
        return phedron_db_pb2.SyncProfilesResponse(
            synced=synced,
            area_profile_count=area_count,
            business_profile_count=bp_count,
        )

    async def ListAreaProfiles(self, request, context):
        await self._sync_manager.ensure_schema_and_sync(self._pool)
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM area_profiles ORDER BY id ASC")
        return phedron_db_pb2.ListAreaProfilesResponse(
            profiles=[_to_area_profile_msg(row) for row in rows]
        )

    async def GetAreaProfile(self, request, context):
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM area_profiles WHERE id = $1", request.id)
        if row is None:
            await context.abort(grpc.StatusCode.NOT_FOUND, f"Region profile {request.id} not found")
        return _to_area_profile_msg(row)

    async def ListBusinessProfiles(self, request, context):
        await self._sync_manager.ensure_schema_and_sync(self._pool)
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM business_profiles ORDER BY id ASC")
        return phedron_db_pb2.ListBusinessProfilesResponse(
            profiles=[_to_business_profile_msg(row) for row in rows]
        )

    async def GetBusinessProfile(self, request, context):
        async with self._pool.acquire() as conn:
            if request.has_id:
                row = await conn.fetchrow("SELECT * FROM business_profiles WHERE id = $1", request.id)
            elif request.code:
                row = await conn.fetchrow("SELECT * FROM business_profiles WHERE code = $1", request.code)
            else:
                row = await conn.fetchrow("SELECT * FROM business_profiles ORDER BY id ASC LIMIT 1")
        if row is None:
            await context.abort(grpc.StatusCode.NOT_FOUND, "Business profile not found")
        return _to_business_profile_msg(row)

    async def ListArticles(self, request, context):
        conditions: list[str] = []
        args: list[object] = []
        if request.active_only:
            conditions.append("active IS TRUE")
        if request.categories:
            args.append(list(request.categories))
            conditions.append(f"category = ANY(${len(args)}::text[])")

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT * FROM articles {where_clause} ORDER BY id ASC"
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(query, *args)

        return phedron_db_pb2.ListArticlesResponse(
            articles=[
                phedron_db_pb2.ArticleMessage(
                    id=row["id"],
                    sku=row["sku"],
                    name=row["name"],
                    category=row["category"],
                    price=float(row["price"]),
                    uom=row["uom"],
                    pack_unit_no=row["pack_unit_no"],
                    active=bool(row["active"]),
                    temperature_class=_TEMP_CLASS_TO_PROTO.get(
                        str(row.get("temperature_class") or "AMBIENT").strip().upper(),
                        business_profile_pb2.AMBIENT,
                    ),
                )
                for row in rows
            ]
        )

    async def ListCustomers(self, request, context):
        limit = max(1, min(200, request.limit or 50))
        async with self._pool.acquire() as conn:
            if request.has_area_profile_id:
                rows = await conn.fetch(
                    """
                    SELECT * FROM customers
                    WHERE area_profile_id = $1
                    ORDER BY created_at DESC
                    LIMIT $2
                    """,
                    request.area_profile_id,
                    limit,
                )
            else:
                rows = await conn.fetch(
                    "SELECT * FROM customers ORDER BY created_at DESC LIMIT $1",
                    limit,
                )
            addr_map = await _fetch_addresses_map(conn, [int(r["id"]) for r in rows])
        return phedron_db_pb2.ListCustomersResponse(
            customers=[_to_customer_msg(row, addr_map.get(int(row["id"]), [])) for row in rows]
        )

    async def GetCustomerByNo(self, request, context):
        if not _CUSTOMER_NO_RE.match(request.customer_no):
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "customer_no must match ^[A-Za-z0-9_-]{1,64}$",
            )
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM customers WHERE customer_no = $1",
                request.customer_no,
            )
            if row is None:
                await context.abort(
                    grpc.StatusCode.NOT_FOUND,
                    f"Customer '{request.customer_no}' not found",
                )
            addr_map = await _fetch_addresses_map(conn, [int(row["id"])])
        return _to_customer_msg(row, addr_map.get(int(row["id"]), []))

    async def PickEligibleCustomers(self, request, context):
        limit = max(1, min(10000, request.limit or 25))
        allowed_cities = [
            city.strip().lower()
            for city in (request.allowed_cities or [])
            if city and city.strip()
        ]
        if not allowed_cities:
            return phedron_db_pb2.ListCustomersResponse(customers=[])
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT c.* FROM customers c
                WHERE c.area_profile_id = $1
                  AND EXISTS (
                      SELECT 1
                      FROM customer_addresses a
                      WHERE a.customer_id = c.id
                        AND UPPER(TRIM(a.country)) = UPPER(TRIM($2))
                        AND LOWER(TRIM(a.place_name)) = ANY($3::text[])
                  )
                ORDER BY RANDOM()
                LIMIT $4
                """,
                request.area_profile_id,
                request.country_code,
                allowed_cities,
                limit,
            )
            addr_map = await _fetch_addresses_map(conn, [int(r["id"]) for r in rows])
        return phedron_db_pb2.ListCustomersResponse(
            customers=[_to_customer_msg(row, addr_map.get(int(row["id"]), [])) for row in rows]
        )

    async def CreateCustomer(self, request, context):
        if not _CUSTOMER_NO_RE.match(request.customer_no):
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "customerNo must be 1..64 characters matching ^[A-Za-z0-9_-]+$",
            )
        customer_type = _PROTO_TO_CUSTOMER_TYPE.get(request.customer_type)
        if customer_type is None:
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "customerType must be one of PRIVATE, BUSINESS, GOVERNMENTAL",
            )
        classification = _PROTO_TO_CLASSIFICATION.get(request.customer_classification)
        if classification is None:
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "customerClassification must be one of AX..CZ",
            )

        region_profiles = [rp.strip() for rp in request.region_profile if rp.strip()]
        for addr in request.customer_addresses:
            if addr.has_geo_location:
                lat = float(addr.geo_location.latitude)
                lon = float(addr.geo_location.longitude)
                if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
                    await context.abort(
                        grpc.StatusCode.INVALID_ARGUMENT,
                        "geoLocation latitude (-90..90) or longitude (-180..180) out of range",
                    )

        async with self._pool.acquire() as conn:
            area_profile_id: int | None = (
                request.area_profile_id if request.has_area_profile_id and request.area_profile_id > 0 else None
            )
            if area_profile_id is None and region_profiles:
                area_profile_id = await conn.fetchval(
                    """
                    SELECT id FROM area_profiles
                    WHERE LOWER(code) = LOWER($1) OR LOWER(name) = LOWER($1)
                    LIMIT 1
                    """,
                    region_profiles[0],
                )
            if area_profile_id is None:
                area_profile_id = await conn.fetchval(
                    "SELECT id FROM area_profiles ORDER BY id ASC LIMIT 1"
                )
            if area_profile_id is None:
                await context.abort(
                    grpc.StatusCode.FAILED_PRECONDITION,
                    "No area profile available to anchor customer record",
                )

            try:
                async with conn.transaction():
                    cust_row = await conn.fetchrow(
                        """
                        INSERT INTO customers (
                            customer_no, customer_type, customer_classification,
                            region_profiles, area_profile_id, email, phone
                        ) VALUES ($1, $2, $3, $4::jsonb, $5, $6, $7)
                        RETURNING *
                        """,
                        request.customer_no,
                        customer_type,
                        classification,
                        region_profiles,
                        area_profile_id,
                        request.email or "",
                        request.phone or "",
                    )
                    addr_rows: list[asyncpg.Record] = []
                    for addr in request.customer_addresses:
                        lat_val = float(addr.geo_location.latitude) if addr.has_geo_location else None
                        lon_val = float(addr.geo_location.longitude) if addr.has_geo_location else None
                        addr_row = await conn.fetchrow(
                            """
                            INSERT INTO customer_addresses (
                                customer_id, first_name, last_name, street, house_no,
                                postal_code, place_name, country, latitude, longitude,
                                address_detail, instructions
                            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)
                            RETURNING *
                            """,
                            cust_row["id"],
                            addr.first_name[:100],
                            (addr.last_name or "")[:100],
                            addr.street[:150],
                            addr.house_no[:20],
                            addr.postal_code[:20],
                            addr.place_name[:100],
                            addr.country[:60],
                            lat_val,
                            lon_val,
                            (addr.address_detail or "")[:255],
                            (addr.instructions or "")[:255],
                        )
                        addr_rows.append(addr_row)
            except asyncpg.UniqueViolationError:
                await context.abort(
                    grpc.StatusCode.ALREADY_EXISTS,
                    f"A customer with customerNo '{request.customer_no}' already exists",
                )
            except (asyncpg.CheckViolationError, asyncpg.ForeignKeyViolationError) as exc:
                await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))

        return _to_customer_msg(cust_row, addr_rows)

    async def CreateSimulationRun(self, request, context):
        bp_id = request.business_profile_id if request.has_business_profile_id else None
        created_by = _sanitize_created_by(request.created_by)
        categories = [str(c) for c in (request.article_categories or [])]
        temp_contrib = [
            {
                "temperature_class": _PROTO_TO_TEMP_CLASS.get(tc.temperature_class, "AMBIENT"),
                "contribution_factor": max(1, min(100, int(tc.contribution_factor))),
            }
            for tc in (request.temperature_contribution or [])
            if int(tc.contribution_factor) >= 1
        ]
        async with self._pool.acquire() as conn:
            try:
                row = await conn.fetchrow(
                    """
                    WITH inserted AS (
                        INSERT INTO simulation_runs (
                            area_profile_id, business_profile_id, mode, concurrency,
                            existing_customer_ratio, target_orders, average_order_lines,
                            outlier_exceed_percentage, triggered_by, status,
                            created_by, article_categories, temperature_contribution
                        ) VALUES (
                            $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                            $11, $12::jsonb, $13::jsonb
                        )
                        RETURNING *
                    )
                    SELECT
                        i.*,
                        ap.name AS area_profile_name,
                        bp.name AS business_profile_name
                    FROM inserted i
                    LEFT JOIN area_profiles ap ON ap.id = i.area_profile_id
                    LEFT JOIN business_profiles bp ON bp.id = i.business_profile_id
                    """,
                    request.area_profile_id,
                    bp_id,
                    request.mode,
                    request.concurrency,
                    request.existing_customer_ratio,
                    request.target_orders,
                    request.average_order_lines,
                    request.outlier_exceed_percentage,
                    request.triggered_by,
                    request.status,
                    created_by,
                    categories,
                    temp_contrib,
                )
            except asyncpg.UniqueViolationError as exc:
                await context.abort(
                    grpc.StatusCode.ALREADY_EXISTS,
                    f"Another simulation run is already active for region profile {request.area_profile_id}",
                )
                raise exc
        return _to_simulation_run_msg(row)

    async def UpdateSimulationRunProgress(self, request, context):
        run_uuid = UUID(request.id)
        finished_at = (
            datetime.fromisoformat(request.finished_at)
            if request.has_finished_at and request.finished_at
            else None
        )
        started_at = (
            datetime.fromisoformat(request.started_at)
            if request.has_started_at and request.started_at
            else None
        )
        events_json = [
            {
                "timestamp": ev.timestamp,
                "shopper_id": ev.shopper_id,
                "customer_no": ev.customer_no,
                "reservation_no": ev.reservation_no if ev.has_reservation_no else None,
                "action": ev.action,
                "reason": ev.reason,
                "detail": ev.detail,
            }
            for ev in request.event_log
        ]
        async with self._pool.acquire() as conn:
            try:
                if started_at is not None:
                    result = await conn.execute(
                        """
                        UPDATE simulation_runs
                        SET completed_orders = $2,
                            failed_orders = $3,
                            aborted_orders = $4,
                            new_customers_created = $5,
                            existing_customers_reused = $6,
                            timeslot_adjustments = $7,
                            status = $8,
                            event_log = $9::jsonb,
                            finished_at = $10,
                            started_at = $11
                        WHERE id = $1
                        """,
                        run_uuid,
                        request.completed_orders,
                        request.failed_orders,
                        request.aborted_orders,
                        request.new_customers_created,
                        request.existing_customers_reused,
                        request.timeslot_adjustments,
                        request.status,
                        events_json,
                        finished_at,
                        started_at,
                    )
                else:
                    result = await conn.execute(
                        """
                        UPDATE simulation_runs
                        SET completed_orders = $2,
                            failed_orders = $3,
                            aborted_orders = $4,
                            new_customers_created = $5,
                            existing_customers_reused = $6,
                            timeslot_adjustments = $7,
                            status = $8,
                            event_log = $9::jsonb,
                            finished_at = $10
                        WHERE id = $1
                        """,
                        run_uuid,
                        request.completed_orders,
                        request.failed_orders,
                        request.aborted_orders,
                        request.new_customers_created,
                        request.existing_customers_reused,
                        request.timeslot_adjustments,
                        request.status,
                        events_json,
                        finished_at,
                    )
            except asyncpg.UniqueViolationError as exc:
                await context.abort(
                    grpc.StatusCode.FAILED_PRECONDITION,
                    "Another simulation run is already active for this region profile",
                )
                raise exc
        return phedron_db_pb2.UpdateSimulationRunProgressResponse(
            updated=result.endswith("1")
        )

    async def GetSimulationRun(self, request, context):
        run_uuid = UUID(request.id)
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT
                    r.*,
                    ap.name AS area_profile_name,
                    bp.name AS business_profile_name
                FROM simulation_runs r
                LEFT JOIN area_profiles ap ON ap.id = r.area_profile_id
                LEFT JOIN business_profiles bp ON bp.id = r.business_profile_id
                WHERE r.id = $1
                """,
                run_uuid,
            )
        if row is None:
            await context.abort(grpc.StatusCode.NOT_FOUND, "Simulation run not found")
        return _to_simulation_run_msg(row)

    async def ListSimulationRuns(self, request, context):
        limit = max(1, min(100, request.limit or 20))
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    r.*,
                    ap.name AS area_profile_name,
                    bp.name AS business_profile_name
                FROM simulation_runs r
                LEFT JOIN area_profiles ap ON ap.id = r.area_profile_id
                LEFT JOIN business_profiles bp ON bp.id = r.business_profile_id
                ORDER BY r.created_at DESC
                LIMIT $1
                """,
                limit,
            )
        return phedron_db_pb2.ListSimulationRunsResponse(
            runs=[_to_simulation_run_msg(row) for row in rows]
        )

    async def GetDatabaseStatus(self, request, context):
        retention_days = int(request.retention_days)
        if retention_days < 0 or retention_days > 3650:
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "retention_days must be between 0 and 3650",
            )

        await self._sync_manager.ensure_schema_and_sync(self._pool)
        ingest_path, ingest_doc = load_articles_ingest(self._settings)
        cutoff_at = datetime.now(timezone.utc) - timedelta(days=retention_days)

        async with self._pool.acquire() as conn:
            tables = await _collect_table_stats(conn, cutoff_at)

        counts_by_name = {t.table_name: t.row_count for t in tables}
        is_virgin = (
            counts_by_name.get("articles", 0) == 0
            and counts_by_name.get("customers", 0) == 0
            and counts_by_name.get("simulation_runs", 0) == 0
        )
        return phedron_db_pb2.GetDatabaseStatusResponse(
            is_virgin=is_virgin,
            confirmation_keyword=DB_INIT_CONFIRMATION_KEYWORD,
            articles_ingest_source=ingest_path.name,
            articles_ingest_count=len(ingest_doc.articles),
            retention_days=retention_days,
            cutoff_at=cutoff_at.isoformat(),
            tables=tables,
        )

    async def InitializeDatabase(self, request, context):
        await self._sync_manager.ensure_schema_and_sync(self._pool)
        _, ingest_doc = load_articles_ingest(self._settings)

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                active_runs = int(
                    await conn.fetchval(
                        "SELECT COUNT(*) FROM simulation_runs WHERE status IN ('queued', 'running')"
                    )
                    or 0
                )
                if active_runs > 0:
                    await context.abort(
                        grpc.StatusCode.FAILED_PRECONDITION,
                        "Cannot re-initialize database while simulations are queued or running.",
                    )

                cleared_articles = int(await conn.fetchval("SELECT COUNT(*) FROM articles") or 0)
                cleared_customers = int(await conn.fetchval("SELECT COUNT(*) FROM customers") or 0)
                cleared_addresses = int(
                    await conn.fetchval("SELECT COUNT(*) FROM customer_addresses") or 0
                )
                cleared_runs = int(
                    await conn.fetchval("SELECT COUNT(*) FROM simulation_runs") or 0
                )
                was_virgin = (
                    cleared_articles == 0 and cleared_customers == 0 and cleared_runs == 0
                )

                if not was_virgin:
                    if (
                        not request.force_reinit
                        or request.confirmation_keyword.strip() != DB_INIT_CONFIRMATION_KEYWORD
                    ):
                        await context.abort(
                            grpc.StatusCode.FAILED_PRECONDITION,
                            f"Database already contains data. Enter confirmation keyword '{DB_INIT_CONFIRMATION_KEYWORD}' to re-initialize.",
                        )

                await conn.execute(
                    "TRUNCATE TABLE simulation_runs, customer_addresses, customers, articles RESTART IDENTITY;"
                )
                await conn.executemany(
                    """
                    INSERT INTO articles (
                        sku, name, category, price, uom, pack_unit_no, temperature_class, active
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                    ON CONFLICT (sku) DO UPDATE SET
                        name = EXCLUDED.name,
                        category = EXCLUDED.category,
                        price = EXCLUDED.price,
                        uom = EXCLUDED.uom,
                        pack_unit_no = EXCLUDED.pack_unit_no,
                        temperature_class = EXCLUDED.temperature_class,
                        active = EXCLUDED.active
                    """,
                    [
                        (
                            item.sku.strip(),
                            item.name.strip(),
                            item.category.strip(),
                            float(item.price),
                            item.uom.strip(),
                            item.pack_unit_no.strip(),
                            item.temperature_class,
                            bool(item.active),
                        )
                        for item in ingest_doc.articles
                    ],
                )

        _, area_count, bp_count = await self._sync_manager.ensure_schema_and_sync(
            self._pool, force=True
        )
        cutoff_at = datetime.now(timezone.utc) - timedelta(days=30)
        async with self._pool.acquire() as conn:
            tables = await _collect_table_stats(conn, cutoff_at)

        return phedron_db_pb2.InitializeDatabaseResponse(
            was_virgin=was_virgin,
            articles_loaded=len(ingest_doc.articles),
            area_profiles_synced=area_count,
            business_profiles_synced=bp_count,
            cleared_articles=cleared_articles,
            cleared_customers=cleared_customers,
            cleared_customer_addresses=cleared_addresses,
            cleared_simulation_runs=cleared_runs,
            tables=tables,
        )

    async def ReorganizeDatabase(self, request, context):
        retention_days = int(request.retention_days)
        if retention_days < 0 or retention_days > 3650:
            await context.abort(
                grpc.StatusCode.INVALID_ARGUMENT,
                "retention_days must be between 0 and 3650",
            )

        await self._sync_manager.ensure_schema_and_sync(self._pool)
        cutoff_at = datetime.now(timezone.utc) - timedelta(days=retention_days)

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                deleted_runs = int(
                    await conn.fetchval(
                        """
                        WITH deleted AS (
                            DELETE FROM simulation_runs
                            WHERE status NOT IN ('queued', 'running')
                              AND COALESCE(finished_at, started_at) < $1
                            RETURNING id
                        )
                        SELECT COUNT(*) FROM deleted
                        """,
                        cutoff_at,
                    )
                    or 0
                )
                row_counts = await conn.fetchrow(
                    """
                    WITH target_customers AS (
                        SELECT id FROM customers WHERE created_at < $1
                    ),
                    deleted_addresses AS (
                        DELETE FROM customer_addresses
                        WHERE customer_id IN (SELECT id FROM target_customers)
                        RETURNING id
                    ),
                    deleted_customers AS (
                        DELETE FROM customers
                        WHERE id IN (SELECT id FROM target_customers)
                        RETURNING id
                    )
                    SELECT
                        (SELECT COUNT(*) FROM deleted_addresses) AS deleted_addresses,
                        (SELECT COUNT(*) FROM deleted_customers) AS deleted_customers
                    """,
                    cutoff_at,
                )
                deleted_addresses = int(row_counts["deleted_addresses"] or 0) if row_counts else 0
                deleted_customers = int(row_counts["deleted_customers"] or 0) if row_counts else 0

            # VACUUM ANALYZE must execute outside a transaction block in PostgreSQL.
            await conn.execute("VACUUM ANALYZE simulation_runs;")
            await conn.execute("VACUUM ANALYZE customer_addresses;")
            await conn.execute("VACUUM ANALYZE customers;")
            tables = await _collect_table_stats(conn, cutoff_at)

        return phedron_db_pb2.ReorganizeDatabaseResponse(
            retention_days=retention_days,
            cutoff_at=cutoff_at.isoformat(),
            deleted_simulation_runs=deleted_runs,
            deleted_customers=deleted_customers,
            deleted_customer_addresses=deleted_addresses,
            vacuumed=True,
            tables=tables,
        )


class RegionProfileContractServicer(region_profile_pb2_grpc.RegionProfileServiceServicer):
    """Implements the regionprofile.v1.RegionProfileService gRPC contract."""

    def __init__(self, pool: asyncpg.Pool, sync_manager: ProfileSyncManager) -> None:
        self._pool = pool
        self._sync_manager = sync_manager

    async def GetRegionProfile(self, request, context):
        await self._sync_manager.ensure_schema_and_sync(self._pool)
        if not request.code.strip():
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "code is required")
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM area_profiles WHERE LOWER(code) = LOWER($1) LIMIT 1",
                request.code.strip(),
            )
        if row is None:
            await context.abort(
                grpc.StatusCode.NOT_FOUND, f"RegionProfile '{request.code}' not found"
            )
        return region_profile_pb2.GetRegionProfileResponse(
            profile=_to_contract_region_profile_msg(row)
        )

    async def ListRegionProfiles(self, request, context):
        await self._sync_manager.ensure_schema_and_sync(self._pool)
        version_filter = request.version.strip()
        async with self._pool.acquire() as conn:
            if version_filter:
                rows = await conn.fetch(
                    "SELECT * FROM area_profiles WHERE config_version = $1 ORDER BY id ASC",
                    version_filter,
                )
            else:
                rows = await conn.fetch("SELECT * FROM area_profiles ORDER BY id ASC")
        active_version = version_filter or (
            str(rows[0].get("config_version") or "1.0") if rows else "1.0"
        )
        return region_profile_pb2.ListRegionProfilesResponse(
            config=region_profile_pb2.RegionProfileConfig(
                version=active_version,
                profiles=[_to_contract_region_profile_msg(row) for row in rows],
            )
        )

    async def UpsertRegionProfile(self, request, context):
        p = request.profile
        mode_str = _PROTO_TO_DELIVERY_MODE.get(p.default_mode, "normal")
        has_max_orders = p.HasField("max_orders")
        raw_payload = {
            "config_version": "1.0",
            "code": p.code,
            "name": p.name,
            "locale": p.locale,
            "country_code": p.country_code,
            "core_city": p.core_city,
            "allowed_cities": [
                {
                    "name": c.name,
                    "postal_code_patterns": list(c.postal_code_patterns),
                }
                for c in p.allowed_cities
            ],
            "concurrent_shoppers": {
                "min": p.concurrent_shoppers.min if p.HasField("concurrent_shoppers") else 1,
                "max": p.concurrent_shoppers.max if p.HasField("concurrent_shoppers") else 10,
                "default_value": (
                    p.concurrent_shoppers.default_value
                    if p.HasField("concurrent_shoppers")
                    else 5
                ),
            },
            "max_orders": int(p.max_orders) if has_max_orders else None,
            "default_order_count": p.default_order_count,
            "existing_customer_ratio": p.existing_customer_ratio,
            "default_mode": mode_str,
        }
        try:
            validated = RegionProfileConfig.model_validate(raw_payload)
        except Exception as exc:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))

        allowed_cities_json = [c.model_dump() for c in validated.allowed_cities]
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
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
                ON CONFLICT (code) DO UPDATE SET
                    config_version = EXCLUDED.config_version,
                    name = EXCLUDED.name,
                    locale = EXCLUDED.locale,
                    country_code = EXCLUDED.country_code,
                    default_city = EXCLUDED.default_city,
                    allowed_cities = EXCLUDED.allowed_cities,
                    postal_code_patterns = EXCLUDED.postal_code_patterns,
                    default_order_count = EXCLUDED.default_order_count,
                    max_orders = EXCLUDED.max_orders,
                    existing_customer_ratio = EXCLUDED.existing_customer_ratio,
                    default_mode = EXCLUDED.default_mode,
                    min_concurrency = EXCLUDED.min_concurrency,
                    max_concurrency = EXCLUDED.max_concurrency,
                    default_concurrency = EXCLUDED.default_concurrency
                RETURNING *
                """,
                validated.config_version,
                validated.code,
                validated.name,
                validated.locale,
                validated.country_code,
                validated.core_city,
                allowed_cities_json,
                validated.postal_code_patterns,
                validated.default_order_count,
                validated.max_orders,
                validated.existing_customer_ratio,
                validated.default_mode,
                validated.concurrent_shoppers.min,
                validated.concurrent_shoppers.max,
                validated.concurrent_shoppers.default_value,
            )
        return region_profile_pb2.UpsertRegionProfileResponse(
            profile=_to_contract_region_profile_msg(row)
        )


def _build_server_credentials(settings: Settings) -> grpc.ServerCredentials:
    cert = Path(settings.DB_GRPC_TLS_CERT_FILE).read_bytes()
    key = Path(settings.DB_GRPC_TLS_KEY_FILE).read_bytes()
    root_ca = Path(settings.DB_GRPC_TLS_CA_FILE).read_bytes() if settings.DB_GRPC_TLS_CA_FILE else None
    if settings.DB_GRPC_TLS_REQUIRE_CLIENT_AUTH and not root_ca:
        raise ValueError(
            "DB_GRPC_TLS_REQUIRE_CLIENT_AUTH=true requires DB_GRPC_TLS_CA_FILE to verify client certificates."
        )
    return grpc.ssl_server_credentials(
        [(key, cert)],
        root_certificates=root_ca,
        require_client_auth=settings.DB_GRPC_TLS_REQUIRE_CLIENT_AUTH,
    )


async def serve() -> None:
    settings = get_settings()
    configure_ndjson_logging(settings.effective_service_name, settings.LOG_LEVEL)
    from .telemetry import init_telemetry, shutdown_telemetry

    init_telemetry(settings)
    pool = await asyncpg.create_pool(
        dsn=settings.asyncpg_dsn,
        min_size=settings.POSTGRES_POOL_MIN_SIZE,
        max_size=settings.POSTGRES_POOL_MAX_SIZE,
        init=_init_asyncpg_connection,
    )

    sync_manager = ProfileSyncManager(settings)
    await sync_manager.ensure_schema_and_sync(pool, force=True)

    server = grpc.aio.server(
        options=[
            ("grpc.keepalive_time_ms", 15000),
            ("grpc.keepalive_timeout_ms", 5000),
            ("grpc.http2.max_pings_without_data", 0),
            ("grpc.max_send_message_length", 16 * 1024 * 1024),
            ("grpc.max_receive_message_length", 16 * 1024 * 1024),
        ]
    )

    servicer = PhedronDatabaseServicer(pool, sync_manager, settings)
    phedron_db_pb2_grpc.add_PhedronDatabaseServiceServicer_to_server(servicer, server)

    region_servicer = RegionProfileContractServicer(pool, sync_manager)
    region_profile_pb2_grpc.add_RegionProfileServiceServicer_to_server(region_servicer, server)

    health_servicer = health.aio.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    await health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)

    listen_addr = f"{settings.DB_GRPC_HOST}:{settings.DB_GRPC_PORT}"
    if settings.DB_GRPC_TLS_ENABLED:
        server.add_secure_port(listen_addr, _build_server_credentials(settings))
    else:
        server.add_insecure_port(listen_addr)

    await server.start()
    logger.info(
        "db-grpc server listening (address=%s, tls_enabled=%s, log_level=%s)",
        listen_addr,
        settings.DB_GRPC_TLS_ENABLED,
        settings.LOG_LEVEL,
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    await stop_event.wait()
    logger.info("db-grpc server shutting down gracefully")
    await server.stop(grace=5.0)
    await pool.close()
    shutdown_telemetry()


if __name__ == "__main__":
    asyncio.run(serve())
