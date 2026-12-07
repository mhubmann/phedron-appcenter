import asyncio
import json
import signal
from datetime import datetime
from pathlib import Path
from uuid import UUID
import asyncpg
import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from .config import Settings, get_settings
from .generated import phedron_db_pb2, phedron_db_pb2_grpc
from .profile_sync import ProfileSyncManager


async def _init_asyncpg_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec(
        "jsonb",
        encoder=json.dumps,
        decoder=json.loads,
        schema="pg_catalog",
    )


def _to_area_profile_msg(row: asyncpg.Record) -> phedron_db_pb2.AreaProfileMessage:
    return phedron_db_pb2.AreaProfileMessage(
        id=row["id"],
        code=row["code"],
        name=row["name"],
        locale=row["locale"],
        country_code=row["country_code"],
        default_city=row["default_city"],
        allowed_cities=list(row["allowed_cities"] or []),
        postal_code_patterns=list(row["postal_code_patterns"] or []),
        default_order_count=row["default_order_count"],
        has_max_orders=row["max_orders"] is not None,
        max_orders=int(row["max_orders"]) if row["max_orders"] is not None else 0,
        existing_customer_ratio=float(row["existing_customer_ratio"]),
        default_mode=row["default_mode"],
        min_concurrency=row["min_concurrency"],
        max_concurrency=row["max_concurrency"],
        default_concurrency=row["default_concurrency"],
    )


def _to_business_profile_msg(row: asyncpg.Record) -> phedron_db_pb2.BusinessProfileMessage:
    return phedron_db_pb2.BusinessProfileMessage(
        id=row["id"],
        code=row["code"],
        name=row["name"],
        description=row["description"] or "",
        article_categories=list(row["article_categories"] or []),
        average_order_lines=row["average_order_lines"],
        outlier_exceed_percentage=float(row["outlier_exceed_percentage"]),
    )


def _to_customer_msg(row: asyncpg.Record) -> phedron_db_pb2.CustomerMessage:
    created = row["created_at"]
    created_iso = created.isoformat() if hasattr(created, "isoformat") else str(created)
    return phedron_db_pb2.CustomerMessage(
        id=row["id"],
        external_customer_no=row["external_customer_no"],
        first_name=row["first_name"],
        last_name=row["last_name"],
        email=row["email"],
        phone=row["phone"],
        street=row["street"],
        house_number=row["house_number"],
        postal_code=row["postal_code"],
        city=row["city"],
        country_code=row["country_code"],
        area_profile_id=row["area_profile_id"],
        created_at=created_iso,
    )


def _to_simulation_run_msg(row: asyncpg.Record) -> phedron_db_pb2.SimulationRunMessage:
    started = row["started_at"]
    started_iso = started.isoformat() if hasattr(started, "isoformat") else str(started)
    finished = row["finished_at"]
    finished_iso = finished.isoformat() if finished is not None and hasattr(finished, "isoformat") else ""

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
    )


class PhedronDatabaseServicer(phedron_db_pb2_grpc.PhedronDatabaseServiceServicer):
    def __init__(self, pool: asyncpg.Pool, sync_manager: ProfileSyncManager) -> None:
        self._pool = pool
        self._sync_manager = sync_manager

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
        return phedron_db_pb2.ListCustomersResponse(
            customers=[_to_customer_msg(row) for row in rows]
        )

    async def PickEligibleCustomers(self, request, context):
        limit = max(1, min(100, request.limit or 25))
        allowed_cities = list(request.allowed_cities or [])
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM customers
                WHERE area_profile_id = $1
                  AND country_code = $2
                  AND city = ANY($3::text[])
                ORDER BY RANDOM()
                LIMIT $4
                """,
                request.area_profile_id,
                request.country_code,
                allowed_cities,
                limit,
            )
        return phedron_db_pb2.ListCustomersResponse(
            customers=[_to_customer_msg(row) for row in rows]
        )

    async def CreateCustomer(self, request, context):
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO customers (
                    external_customer_no, first_name, last_name, email, phone,
                    street, house_number, postal_code, city, country_code, area_profile_id
                ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                RETURNING *
                """,
                request.external_customer_no,
                request.first_name,
                request.last_name,
                request.email,
                request.phone,
                request.street,
                request.house_number,
                request.postal_code,
                request.city,
                request.country_code,
                request.area_profile_id,
            )
        return _to_customer_msg(row)

    async def CreateSimulationRun(self, request, context):
        bp_id = request.business_profile_id if request.has_business_profile_id else None
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                WITH inserted AS (
                    INSERT INTO simulation_runs (
                        area_profile_id, business_profile_id, mode, concurrency,
                        existing_customer_ratio, target_orders, average_order_lines,
                        outlier_exceed_percentage, triggered_by, status
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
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
            )
        return _to_simulation_run_msg(row)

    async def UpdateSimulationRunProgress(self, request, context):
        run_uuid = UUID(request.id)
        finished_at = (
            datetime.fromisoformat(request.finished_at)
            if request.has_finished_at and request.finished_at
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
                ORDER BY r.started_at DESC
                LIMIT $1
                """,
                limit,
            )
        return phedron_db_pb2.ListSimulationRunsResponse(
            runs=[_to_simulation_run_msg(row) for row in rows]
        )


def _build_server_credentials(settings: Settings) -> grpc.ServerCredentials:
    cert = Path(settings.DB_GRPC_TLS_CERT_FILE).read_bytes()
    key = Path(settings.DB_GRPC_TLS_KEY_FILE).read_bytes()
    root_ca = Path(settings.DB_GRPC_TLS_CA_FILE).read_bytes() if settings.DB_GRPC_TLS_CA_FILE else None
    return grpc.ssl_server_credentials(
        [(key, cert)],
        root_certificates=root_ca,
        require_client_auth=False,
    )


async def serve() -> None:
    settings = get_settings()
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

    servicer = PhedronDatabaseServicer(pool, sync_manager)
    phedron_db_pb2_grpc.add_PhedronDatabaseServiceServicer_to_server(servicer, server)

    health_servicer = health.aio.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    await health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)

    listen_addr = f"{settings.DB_GRPC_HOST}:{settings.DB_GRPC_PORT}"
    if settings.DB_GRPC_TLS_ENABLED:
        server.add_secure_port(listen_addr, _build_server_credentials(settings))
    else:
        server.add_insecure_port(listen_addr)

    await server.start()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    await stop_event.wait()
    await server.stop(grace=5.0)
    await pool.close()


if __name__ == "__main__":
    asyncio.run(serve())
