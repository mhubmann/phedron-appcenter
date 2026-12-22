import json
import re
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from .auth import (
    require_authenticated_app_user,
    require_order_manager_operator,
    require_pac_admin,
)
from .collision_control import (
    CollisionConflictError,
    CollisionTimeoutError,
    UnifiedCollisionController,
    validate_idempotency_key,
)
from .config import get_settings
from .crowdsec import CrowdSecLapiClient
from .grpc_db_client import (
    CustomerAlreadyExistsError,
    CustomerValidationError,
    DBGrpcClient,
    DatabasePreconditionError,
    DatabaseValidationError,
)
from .models import (
    AreaProfileData,
    ArticleData,
    BusinessProfileData,
    CustomerAddressData,
    CustomerData,
    GeoLocationData,
)
from .oms_client import OMSClient
from .oms_token_manager import OMSTokenManager
from .schemas import (
    AdminDbInitOut,
    AdminDbInitRequest,
    AdminDbReorgOut,
    AdminDbReorgRequest,
    AdminDbStatusOut,
    AreaProfileOut,
    ArticleOut,
    BusinessProfileOut,
    CustomerAddressSchema,
    CustomerCreateRequest,
    CustomerOut,
    GeoLocationSchema,
    SimulationRunOut,
    SimulationStartRequest,
    TemperatureContributionOut,
)
from .security import (
    EnumerationDetector,
    emit_security_event,
    extract_real_client_ip,
    parse_real_ip_headers,
    parse_trusted_proxy_cidrs,
    sanitize_origin,
    sanitize_route,
)
from .simulation_engine import LiveRunState, SimulationManager
from .telemetry import (
    close_telemetry_forwarder,
    forward_otlp_traces,
    get_current_trace_id,
    get_current_traceparent,
    init_telemetry,
    sanitize_otlp_trace_payload,
    shutdown_telemetry,
    telemetry_rate_limiter,
)
from .tls import RuntimeTLSManager

settings = get_settings()
tls_manager = RuntimeTLSManager.get_instance(settings)
token_manager = OMSTokenManager.get_instance(settings)
oms_client = OMSClient(settings, token_manager)
db_client = DBGrpcClient(settings)
collision_controller = UnifiedCollisionController.from_settings(settings)
simulation_manager = SimulationManager(
    settings, oms_client, db_client, collision_controller=collision_controller
)
crowdsec_client = CrowdSecLapiClient(settings)
trusted_proxy_networks = parse_trusted_proxy_cidrs(settings.TRUSTED_PROXY_CIDRS)
real_ip_headers = parse_real_ip_headers(settings.REAL_IP_HEADERS)
allowed_cors_origins = frozenset(settings.cors_origin_list)
enumeration_detector = EnumerationDetector(
    threshold=settings.SECURITY_ENUM_THRESHOLD,
    window_seconds=settings.SECURITY_ENUM_WINDOW_SECONDS,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    tls_manager.start_watcher()
    crowdsec_client.start()
    await collision_controller.start()
    await db_client.sync_profiles(force=True)
    simulation_manager.start_scheduler()
    try:
        yield
    finally:
        await simulation_manager.stop_scheduler()
        await collision_controller.close()
        await crowdsec_client.stop()
        await tls_manager.stop_watcher()
        await oms_client.close()
        await token_manager.close()
        await db_client.close()
        await close_telemetry_forwarder()
        shutdown_telemetry()


app = FastAPI(
    title="Order Manager & Shopper Simulation Platform API",
    version="1.0.0",
    lifespan=lifespan,
)
app.state.crowdsec_client = crowdsec_client

init_telemetry(settings, app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "traceparent",
        "tracestate",
        "baggage",
        "X-Idempotency-Key",
        settings.PLAY_INTEGRITY_HEADER,
    ],
    expose_headers=[
        "traceparent",
        "X-Trace-Id",
        "Retry-After",
        "X-Auth-Block-Reason",
        "X-Collision-Policy",
        "X-Collision-Deduplicated",
    ],
    max_age=600,
)


@app.middleware("http")
async def security_and_trace_middleware(request: Request, call_next):
    source_ip = extract_real_client_ip(request, trusted_proxy_networks, real_ip_headers)
    origin = sanitize_origin(request.headers.get("origin"))
    route = sanitize_route(request.method, request.url.path)
    request.state.source_ip = source_ip
    request.state.origin = origin
    request.state.route = route
    request.state.user_id = None

    # Enforce strict Origin allowlist on API requests when an Origin header is supplied
    if (
        origin is not None
        and request.url.path.startswith("/api/")
        and request.method.upper() != "OPTIONS"
    ):
        normalized_origin = origin.rstrip("/")
        if normalized_origin not in allowed_cors_origins:
            emit_security_event(
                service_name=settings.effective_service_name,
                source_ip=source_ip,
                user_id=None,
                origin=origin,
                event="bad_origin",
                route=route,
                status_code=status.HTTP_403_FORBIDDEN,
                level="WARNING",
                security_log_file=settings.SECURITY_LOG_FILE,
                detail="origin_not_allowed",
            )
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "Origin is not permitted."},
                headers={"X-Auth-Block-Reason": "bad_origin"},
            )

    # Optional short-lived IP/range ban enforcement (disabled by default for mobile CGNAT safety)
    if request.url.path != "/health" and crowdsec_client.enabled:
        ip_ban = crowdsec_client.cache.check_ip(source_ip)
        if ip_ban is not None:
            emit_security_event(
                service_name=settings.effective_service_name,
                source_ip=source_ip,
                user_id=None,
                origin=origin,
                event="crowdsec_ip_banned",
                route=route,
                status_code=status.HTTP_403_FORBIDDEN,
                level="WARNING",
                security_log_file=settings.SECURITY_LOG_FILE,
                detail=ip_ban.reason,
            )
            ip_ban_headers = {"X-Auth-Block-Reason": "crowdsec_ban"}
            if origin is not None and origin.rstrip("/") in allowed_cors_origins:
                ip_ban_headers["Access-Control-Allow-Origin"] = origin.rstrip("/")
                ip_ban_headers["Access-Control-Allow-Credentials"] = "true"
                ip_ban_headers["Access-Control-Expose-Headers"] = "X-Auth-Block-Reason"
                ip_ban_headers["Vary"] = "Origin"
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "Access blocked by security policy."},
                headers=ip_ban_headers,
            )

    response = await call_next(request)

    if response.status_code == status.HTTP_404_NOT_FOUND and (
        request.url.path.startswith("/api/customers/")
        or request.url.path.startswith("/api/simulations/")
    ):
        user_id = getattr(request.state, "user_id", None)
        if enumeration_detector.record_not_found(source_ip, user_id):
            emit_security_event(
                service_name=settings.effective_service_name,
                source_ip=source_ip,
                user_id=user_id,
                origin=origin,
                event="id_enumeration_suspect",
                route=route,
                status_code=status.HTTP_404_NOT_FOUND,
                level="WARNING",
                security_log_file=settings.SECURITY_LOG_FILE,
                detail="repeated_404_lookups",
            )

    trace_id = get_current_trace_id()
    traceparent = get_current_traceparent()
    if trace_id:
        response.headers.setdefault("X-Trace-Id", trace_id)
    if traceparent:
        response.headers.setdefault("traceparent", traceparent)
    return response


_CUSTOMER_NO_PATH_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    if request.url.path.startswith("/api/customers"):
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": exc.errors()},
        )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": exc.errors()},
    )


def _to_customer_out(customer: CustomerData) -> CustomerOut:
    addresses = [
        CustomerAddressSchema(
            firstName=addr.first_name,
            lastName=addr.last_name,
            street=addr.street,
            houseNo=addr.house_no,
            postalCode=addr.postal_code,
            placeName=addr.place_name,
            country=addr.country,
            geoLocation=(
                GeoLocationSchema(
                    latitude=addr.geo_location.latitude,
                    longitude=addr.geo_location.longitude,
                )
                if addr.geo_location is not None
                else None
            ),
            addressDetail=addr.address_detail,
            instructions=addr.instructions,
        )
        for addr in customer.customer_addresses
    ]
    return CustomerOut(
        id=customer.id,
        customerNo=customer.customer_no,
        customerType=customer.customer_type,  # type: ignore[arg-type]
        customerClassification=customer.customer_classification,  # type: ignore[arg-type]
        regionProfile=customer.region_profile or None,
        customerAddresses=addresses,
        areaProfileId=customer.area_profile_id,
        email=customer.email,
        phone=customer.phone,
        createdAt=customer.created_at,
    )


@app.get("/health")
async def healthcheck() -> dict[str, Any]:
    db_health = await db_client.healthcheck()
    return {
        "status": "ok" if db_health["ok"] else "degraded",
        "tls_enabled": tls_manager.tls_enabled,
        "tls_min_version": tls_manager.tls_min_version_label,
        "db_transport": "grpc",
        "oms_transport": "rest-json",
        "collision_provider": collision_controller.provider_name,
        "collision_default_policy": collision_controller.default_policy.wire_name,
        "db_gateway": db_health,
    }


@app.get("/api/auth/session")
async def get_transient_session(
    auth_ctx: dict[str, Any] = Depends(require_authenticated_app_user),
) -> dict[str, Any]:
    return {
        "authorized": True,
        "application": settings.ORDER_MANAGER_RESOURCE_ID,
        "permission_profile": settings.ORDER_MANAGER_ROLE,
        "admin_role": settings.ADMIN_ROLE,
        "is_operator": bool(auth_ctx.get("is_operator")),
        "is_admin": bool(auth_ctx.get("is_admin")),
        "roles": auth_ctx["roles"],
    }


@app.get("/api/area-profiles", response_model=list[AreaProfileOut])
async def list_area_profiles(
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> list[AreaProfileData]:
    return await db_client.list_area_profiles()


@app.get("/api/business-profiles", response_model=list[BusinessProfileOut])
async def list_business_profiles(
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> list[BusinessProfileData]:
    return await db_client.list_business_profiles()


@app.get("/api/articles", response_model=list[ArticleOut])
async def list_articles(
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> list[ArticleData]:
    return await db_client.list_articles()


@app.get("/api/customers", response_model=list[CustomerOut])
async def list_customers(
    area_profile_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> list[CustomerOut]:
    customers = await db_client.list_customers(
        area_profile_id=area_profile_id, limit=limit
    )
    return [_to_customer_out(c) for c in customers]


@app.post(
    "/api/customers",
    response_model=CustomerOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_customer(
    body: CustomerCreateRequest,
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> CustomerOut:
    addresses = [
        CustomerAddressData(
            first_name=addr.firstName,
            last_name=addr.lastName,
            street=addr.street,
            house_no=addr.houseNo,
            postal_code=addr.postalCode,
            place_name=addr.placeName,
            country=addr.country,
            geo_location=(
                GeoLocationData(
                    latitude=addr.geoLocation.latitude,
                    longitude=addr.geoLocation.longitude,
                )
                if addr.geoLocation is not None
                else None
            ),
            address_detail=addr.addressDetail,
            instructions=addr.instructions,
        )
        for addr in body.customerAddresses
    ]
    try:
        created = await db_client.create_customer(
            customer_no=body.customerNo,
            customer_type=body.customerType,
            customer_classification=body.customerClassification,
            region_profile=body.regionProfile,
            customer_addresses=addresses,
        )
    except CustomerAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except CustomerValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return _to_customer_out(created)


@app.get("/api/customers/{customer_no}", response_model=CustomerOut)
async def get_customer_by_no(
    customer_no: str,
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> CustomerOut:
    if not _CUSTOMER_NO_PATH_RE.match(customer_no):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid customerNo format",
        )
    customer = await db_client.get_customer_by_no(customer_no)
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Customer '{customer_no}' not found",
        )
    return _to_customer_out(customer)


def _simulation_out_from_live(live: LiveRunState) -> SimulationRunOut:
    return SimulationRunOut(
        id=live.run_id,
        area_profile_id=live.area_profile_id,
        area_profile_name=live.area_profile_name,
        business_profile_id=live.business_profile_id,
        business_profile_name=live.business_profile_name,
        mode=live.mode,  # type: ignore[arg-type]
        concurrency=live.concurrency,
        existing_customer_ratio=live.existing_customer_ratio,
        target_orders=live.target_orders,
        average_order_lines=live.average_order_lines,
        outlier_exceed_percentage=live.outlier_exceed_percentage,
        completed_orders=live.completed_orders,
        failed_orders=live.failed_orders,
        aborted_orders=live.aborted_orders,
        new_customers_created=live.new_customers_created,
        existing_customers_reused=live.existing_customers_reused,
        timeslot_adjustments=live.timeslot_adjustments,
        triggered_by=live.triggered_by,
        status=live.status,
        event_log=live.event_log,  # type: ignore[arg-type]
        created_at=live.created_at,
        created_by=live.created_by or "n/a",
        article_categories=list(live.article_categories or []),
        temperature_contribution=[
            TemperatureContributionOut(
                temperature_class=tc.temperature_class,  # type: ignore[arg-type]
                contribution_factor=tc.contribution_factor,
            )
            for tc in (live.temperature_contribution or [])
        ],
        queue_position=simulation_manager.get_queue_position(live.run_id),
        collision_policy=live.collision_policy,  # type: ignore[arg-type]
        started_at=live.started_at,
        finished_at=live.finished_at,
    )


def _simulation_out_from_db(run: Any) -> SimulationRunOut:
    return SimulationRunOut(
        id=run.id,
        area_profile_id=run.area_profile_id,
        area_profile_name=run.area_profile_name,
        business_profile_id=run.business_profile_id,
        business_profile_name=run.business_profile_name,
        mode=run.mode,  # type: ignore[arg-type]
        concurrency=run.concurrency,
        existing_customer_ratio=run.existing_customer_ratio,
        target_orders=run.target_orders,
        average_order_lines=run.average_order_lines,
        outlier_exceed_percentage=run.outlier_exceed_percentage,
        completed_orders=run.completed_orders,
        failed_orders=run.failed_orders,
        aborted_orders=run.aborted_orders,
        new_customers_created=run.new_customers_created,
        existing_customers_reused=run.existing_customers_reused,
        timeslot_adjustments=run.timeslot_adjustments,
        triggered_by=run.triggered_by,
        status=run.status,
        event_log=run.event_log,  # type: ignore[arg-type]
        created_at=run.created_at or run.started_at,  # type: ignore[arg-type]
        created_by=(run.created_by or "").strip() or "n/a",
        article_categories=list(run.article_categories or []),
        temperature_contribution=[
            TemperatureContributionOut(
                temperature_class=tc.temperature_class,  # type: ignore[arg-type]
                contribution_factor=tc.contribution_factor,
            )
            for tc in (run.temperature_contribution or [])
        ],
        queue_position=simulation_manager.get_queue_position(run.id),
        started_at=run.started_at,  # type: ignore[arg-type]
        finished_at=run.finished_at,
    )


@app.get("/api/simulations", response_model=list[SimulationRunOut])
async def list_simulations(
    limit: int = Query(default=50, ge=1, le=100),
    _auth: dict[str, Any] = Depends(require_authenticated_app_user),
) -> list[SimulationRunOut]:
    runs = await db_client.list_simulation_runs(limit=limit)

    output: list[SimulationRunOut] = []
    for run in runs:
        live = simulation_manager.get_live_state(run.id)
        if live is not None:
            output.append(_simulation_out_from_live(live))
        else:
            output.append(_simulation_out_from_db(run))
    return output


@app.post("/api/simulations/start", response_model=SimulationRunOut, status_code=status.HTTP_202_ACCEPTED)
async def start_simulation(
    body: SimulationStartRequest,
    request: Request,
    response: Response,
    auth_ctx: dict[str, Any] = Depends(require_order_manager_operator),
) -> SimulationRunOut:
    # Persist strictly the opaque OIDC 'sub' (or 'n/a'); never persist name, email, or username.
    actor_sub = str(auth_ctx.get("sub") or "n/a").strip() or "n/a"
    raw_header_idem = request.headers.get("x-idempotency-key")
    try:
        idem_key = validate_idempotency_key(body.idempotency_key or raw_header_idem)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        live, effective_policy, deduplicated = await simulation_manager.start_simulation_intent(
            area_profile_id=body.area_profile_id,
            business_profile_id=body.business_profile_id,
            target_orders=body.target_orders,
            existing_customer_ratio=body.existing_customer_ratio,
            concurrency=body.concurrency,
            mode=body.mode,
            article_categories=body.article_categories,
            average_order_lines=body.average_order_lines,
            outlier_exceed_percentage=body.outlier_exceed_percentage,
            temperature_contribution=body.temperature_contribution,
            triggered_by="manual",
            created_by=actor_sub,
            collision_policy=body.collision_policy,
            idempotency_key=idem_key,
            lock_timeout_seconds=body.lock_timeout_seconds,
        )
    except CollisionConflictError as exc:
        emit_security_event(
            service_name=settings.effective_service_name,
            source_ip=getattr(request.state, "source_ip", "unknown"),
            user_id=actor_sub,
            origin=getattr(request.state, "origin", None),
            event="simulation_collision_rejected",
            route=getattr(request.state, "route", sanitize_route(request.method, request.url.path)),
            status_code=status.HTTP_409_CONFLICT,
            level="INFO",
            security_log_file=settings.SECURITY_LOG_FILE,
            detail="single_winner_conflict",
        )
        headers = {"X-Collision-Policy": "single_winner"}
        if exc.retry_after_seconds is not None:
            headers["Retry-After"] = str(max(1, int(round(exc.retry_after_seconds))))
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            headers=headers,
        ) from exc
    except CollisionTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
            headers={"X-Collision-Policy": "queue"},
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    response.headers["X-Collision-Policy"] = effective_policy.wire_name
    response.headers["X-Collision-Deduplicated"] = "true" if deduplicated else "false"
    out = _simulation_out_from_live(live)
    out.collision_policy = effective_policy.wire_name  # type: ignore[assignment]
    out.deduplicated = deduplicated
    return out


@app.get("/api/simulations/{run_id}", response_model=SimulationRunOut)
async def get_simulation_status(
    run_id: UUID,
    _auth: dict[str, Any] = Depends(require_authenticated_app_user),
) -> SimulationRunOut:
    live = simulation_manager.get_live_state(run_id)
    if live is not None:
        return _simulation_out_from_live(live)

    run = await db_client.get_simulation_run(run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Simulation run not found")

    return _simulation_out_from_db(run)


@app.post("/api/simulations/{run_id}/cancel")
async def cancel_simulation(
    run_id: UUID,
    request: Request,
    auth_ctx: dict[str, Any] = Depends(require_authenticated_app_user),
) -> dict[str, str]:
    actor_sub = str(auth_ctx.get("sub") or "n/a").strip() or "n/a"
    is_admin = bool(auth_ctx.get("is_admin"))
    is_operator = bool(auth_ctx.get("is_operator"))
    result = await simulation_manager.cancel_simulation(
        run_id,
        actor_sub=actor_sub,
        is_admin=is_admin,
        is_operator=is_operator,
    )
    if result == "not_found":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active or queued simulation not found")
    if result == "forbidden":
        emit_security_event(
            service_name=settings.effective_service_name,
            source_ip=getattr(request.state, "source_ip", "unknown"),
            user_id=actor_sub,
            origin=getattr(request.state, "origin", None),
            event="permission_denied",
            route=getattr(request.state, "route", sanitize_route(request.method, request.url.path)),
            status_code=status.HTTP_403_FORBIDDEN,
            level="WARNING",
            security_log_file=settings.SECURITY_LOG_FILE,
            detail="cancel_foreign_queued_job",
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the job owner or a pac-admin user can abort this queued job.",
        )
    return {"status": result}


@app.get("/api/admin/db/status", response_model=AdminDbStatusOut)
async def get_admin_db_status(
    retention_days: int = Query(default=30, ge=0, le=3650),
    _auth: dict[str, Any] = Depends(require_pac_admin),
) -> AdminDbStatusOut:
    try:
        payload = await db_client.get_database_status(retention_days=retention_days)
    except DatabaseValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AdminDbStatusOut(**payload)


@app.post("/api/admin/db/init", response_model=AdminDbInitOut)
async def initialize_admin_db(
    body: AdminDbInitRequest,
    _auth: dict[str, Any] = Depends(require_pac_admin),
) -> AdminDbInitOut:
    if simulation_manager.has_active_simulations():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot initialize database while an active simulation is running.",
        )
    try:
        payload = await db_client.initialize_database(
            force_reinit=body.force_reinit,
            confirmation_keyword=body.confirmation_keyword,
        )
    except DatabasePreconditionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except DatabaseValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AdminDbInitOut(**payload)


@app.post("/api/admin/db/reorg", response_model=AdminDbReorgOut)
async def reorganize_admin_db(
    body: AdminDbReorgRequest,
    _auth: dict[str, Any] = Depends(require_pac_admin),
) -> AdminDbReorgOut:
    try:
        payload = await db_client.reorganize_database(retention_days=body.retention_days)
    except DatabaseValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AdminDbReorgOut(**payload)


@app.post("/api/telemetry/v1/traces", status_code=status.HTTP_202_ACCEPTED)
async def ingest_browser_traces(
    request: Request,
    auth_ctx: dict[str, Any] = Depends(require_authenticated_app_user),
) -> dict[str, Any]:
    """
    Authenticated, size-limited, PII-scrubbed OTLP/HTTP JSON trace proxy.
    Keeps the internal OpenTelemetry Collector private while avoiding cross-origin
    collector CORS exposure for browser and Capacitor PWA clients.
    """
    subject = str(auth_ctx.get("sub") or getattr(request.state, "source_ip", "unknown"))
    if not telemetry_rate_limiter.allow(subject):
        emit_security_event(
            service_name=settings.effective_service_name,
            source_ip=getattr(request.state, "source_ip", "unknown"),
            user_id=auth_ctx.get("sub"),
            origin=getattr(request.state, "origin", None),
            event="rate_limit_exceeded",
            route=getattr(request.state, "route", sanitize_route(request.method, request.url.path)),
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            level="WARNING",
            security_log_file=settings.SECURITY_LOG_FILE,
            detail="telemetry_ingest_rate_limit",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Telemetry ingest rate limit exceeded.",
            headers={"Retry-After": "60"},
        )

    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Content-Type must be application/json.",
        )

    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            if int(raw_length) > settings.OTEL_MAX_INGEST_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="Trace batch exceeds maximum allowed payload size.",
                )
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid Content-Length header.",
            )

    raw_body = await request.body()
    if len(raw_body) > settings.OTEL_MAX_INGEST_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Trace batch exceeds maximum allowed payload size.",
        )

    try:
        parsed_body = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed JSON trace batch.",
        ) from exc

    try:
        sanitized, span_count = sanitize_otlp_trace_payload(
            parsed_body,
            app_env=settings.APP_ENV,
            max_spans=settings.OTEL_MAX_INGEST_SPANS,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    forwarded = False
    if settings.otel_traces_endpoint:
        try:
            forwarded = await forward_otlp_traces(settings, sanitized)
        except Exception:
            # Return 503 so offline-capable PWA clients keep the batch queued and retry cleanly.
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Telemetry collector temporarily unavailable.",
                headers={"Retry-After": "15"},
            )

    return {"accepted": span_count, "forwarded": forwarded}
