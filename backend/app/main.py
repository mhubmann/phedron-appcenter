from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from .auth import require_order_manager_operator
from .config import get_settings
from .grpc_db_client import DBGrpcClient
from .models import AreaProfileData, ArticleData, BusinessProfileData, CustomerData
from .oms_client import OMSClient
from .oms_token_manager import OMSTokenManager
from .schemas import (
    AreaProfileOut,
    ArticleOut,
    BusinessProfileOut,
    CustomerOut,
    SimulationRunOut,
    SimulationStartRequest,
)
from .simulation_engine import SimulationManager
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


app = FastAPI(
    title="Order Manager & Shopper Simulation Platform API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
    auth_ctx: dict[str, Any] = Depends(require_order_manager_operator),
) -> dict[str, Any]:
    return {
        "authorized": True,
        "application": settings.ORDER_MANAGER_RESOURCE_ID,
        "permission_profile": settings.ORDER_MANAGER_ROLE,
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
) -> list[CustomerData]:
    return await db_client.list_customers(area_profile_id=area_profile_id, limit=limit)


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
