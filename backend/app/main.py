import json
import re
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from .auth import (
    require_authenticated_app_user,
    require_order_manager_operator,
    require_pac_admin,
)
from .config import get_settings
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
)
from .simulation_engine import SimulationManager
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
simulation_manager = SimulationManager(settings, oms_client, db_client)


@asynccontextmanager
async def lifespan(_: FastAPI):
    tls_manager.start_watcher()
    await db_client.sync_profiles(force=True)
    simulation_manager.start_scheduler()
    try:
        yield
    finally:
        await simulation_manager.stop_scheduler()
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
    ],
    expose_headers=["traceparent", "X-Trace-Id", "Retry-After"],
    max_age=600,
)


@app.middleware("http")
async def attach_trace_response_headers(request: Request, call_next):
    response = await call_next(request)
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


@app.get("/api/simulations", response_model=list[SimulationRunOut])
async def list_simulations(
    limit: int = Query(default=20, ge=1, le=100),
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> list[SimulationRunOut]:
    runs = await db_client.list_simulation_runs(limit=limit)

    output: list[SimulationRunOut] = []
    for run in runs:
        live = simulation_manager.get_live_state(run.id)
        if live is not None:
            output.append(
                SimulationRunOut(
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
                    started_at=live.started_at,
                    finished_at=live.finished_at,
                )
            )
        else:
            output.append(
                SimulationRunOut(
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
                    started_at=run.started_at,  # type: ignore[arg-type]
                    finished_at=run.finished_at,
                )
            )
    return output


@app.post("/api/simulations/start", response_model=SimulationRunOut, status_code=status.HTTP_202_ACCEPTED)
async def start_simulation(
    body: SimulationStartRequest,
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> SimulationRunOut:
    # Keep user identity strictly transient; never persist operator PII in PostgreSQL.
    try:
        live = await simulation_manager.start_simulation(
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
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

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
        started_at=live.started_at,
        finished_at=live.finished_at,
    )


@app.get("/api/simulations/{run_id}", response_model=SimulationRunOut)
async def get_simulation_status(
    run_id: UUID,
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> SimulationRunOut:
    live = simulation_manager.get_live_state(run_id)
    if live is not None:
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
            started_at=live.started_at,
            finished_at=live.finished_at,
        )

    run = await db_client.get_simulation_run(run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Simulation run not found")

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
        started_at=run.started_at,  # type: ignore[arg-type]
        finished_at=run.finished_at,
    )


@app.post("/api/simulations/{run_id}/cancel")
async def cancel_simulation(
    run_id: UUID,
    _auth: dict[str, Any] = Depends(require_order_manager_operator),
) -> dict[str, str]:
    cancelled = await simulation_manager.cancel_simulation(run_id)
    if not cancelled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active simulation not found")
    return {"status": "cancelling"}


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
    subject = str(auth_ctx.get("sub") or (request.client.host if request.client else "unknown"))
    if not telemetry_rate_limiter.allow(subject):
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
