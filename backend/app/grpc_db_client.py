from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID
import grpc
from .config import Settings
from .generated import phedron_db_pb2, phedron_db_pb2_grpc
from .models import (
    AreaProfileData,
    ArticleData,
    BusinessProfileData,
    CustomerData,
    SimulationRunData,
)


def _area_from_proto(msg: phedron_db_pb2.AreaProfileMessage) -> AreaProfileData:
    return AreaProfileData(
        id=msg.id,
        code=msg.code,
        name=msg.name,
        locale=msg.locale,
        country_code=msg.country_code,
        default_city=msg.default_city,
        allowed_cities=list(msg.allowed_cities),
        postal_code_patterns=list(msg.postal_code_patterns),
        default_order_count=msg.default_order_count,
        max_orders=msg.max_orders if msg.has_max_orders else None,
        existing_customer_ratio=msg.existing_customer_ratio,
        default_mode=msg.default_mode,
        min_concurrency=msg.min_concurrency,
        max_concurrency=msg.max_concurrency,
        default_concurrency=msg.default_concurrency,
    )


def _business_from_proto(msg: phedron_db_pb2.BusinessProfileMessage) -> BusinessProfileData:
    return BusinessProfileData(
        id=msg.id,
        code=msg.code,
        name=msg.name,
        description=msg.description,
        article_categories=list(msg.article_categories),
        average_order_lines=msg.average_order_lines,
        outlier_exceed_percentage=msg.outlier_exceed_percentage,
    )


def _customer_from_proto(msg: phedron_db_pb2.CustomerMessage) -> CustomerData:
    return CustomerData(
        id=msg.id,
        external_customer_no=msg.external_customer_no,
        first_name=msg.first_name,
        last_name=msg.last_name,
        email=msg.email,
        phone=msg.phone,
        street=msg.street,
        house_number=msg.house_number,
        postal_code=msg.postal_code,
        city=msg.city,
        country_code=msg.country_code,
        area_profile_id=msg.area_profile_id,
        created_at=datetime.fromisoformat(msg.created_at),
    )


def _article_from_proto(msg: phedron_db_pb2.ArticleMessage) -> ArticleData:
    return ArticleData(
        id=msg.id,
        sku=msg.sku,
        name=msg.name,
        category=msg.category,
        price=msg.price,
        uom=msg.uom,
        pack_unit_no=msg.pack_unit_no,
        active=msg.active,
    )


def _run_from_proto(msg: phedron_db_pb2.SimulationRunMessage) -> SimulationRunData:
    events = [
        {
            "timestamp": ev.timestamp,
            "shopper_id": ev.shopper_id,
            "customer_no": ev.customer_no,
            "reservation_no": ev.reservation_no if ev.has_reservation_no else None,
            "action": ev.action,
            "reason": ev.reason,
            "detail": ev.detail,
        }
        for ev in msg.event_log
    ]
    return SimulationRunData(
        id=UUID(msg.id),
        area_profile_id=msg.area_profile_id,
        area_profile_name=msg.area_profile_name or None,
        business_profile_id=msg.business_profile_id if msg.has_business_profile_id else None,
        business_profile_name=msg.business_profile_name or None,
        mode=msg.mode,
        concurrency=msg.concurrency,
        existing_customer_ratio=msg.existing_customer_ratio,
        target_orders=msg.target_orders,
        average_order_lines=msg.average_order_lines,
        outlier_exceed_percentage=msg.outlier_exceed_percentage,
        completed_orders=msg.completed_orders,
        failed_orders=msg.failed_orders,
        aborted_orders=msg.aborted_orders,
        new_customers_created=msg.new_customers_created,
        existing_customers_reused=msg.existing_customers_reused,
        timeslot_adjustments=msg.timeslot_adjustments,
        triggered_by=msg.triggered_by,
        status=msg.status,
        event_log=events,
        started_at=datetime.fromisoformat(msg.started_at),
        finished_at=datetime.fromisoformat(msg.finished_at)
        if msg.has_finished_at and msg.finished_at
        else None,
    )


class DBGrpcClient:
    """Async HTTP/2 gRPC client talking binary Protobuf to the db-grpc PostgreSQL gateway."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._channel: grpc.aio.Channel | None = None
        self._stub: phedron_db_pb2_grpc.PhedronDatabaseServiceStub | None = None

    def _ensure_stub(self) -> phedron_db_pb2_grpc.PhedronDatabaseServiceStub:
        if self._stub is not None:
            return self._stub

        options = [
            ("grpc.keepalive_time_ms", 15000),
            ("grpc.keepalive_timeout_ms", 5000),
            ("grpc.http2.max_pings_without_data", 0),
            ("grpc.max_send_message_length", 16 * 1024 * 1024),
            ("grpc.max_receive_message_length", 16 * 1024 * 1024),
        ]

        if self._settings.DB_GRPC_TLS_ENABLED:
            ca_bytes = (
                Path(self._settings.DB_GRPC_TLS_CA_FILE).read_bytes()
                if self._settings.DB_GRPC_TLS_CA_FILE
                else None
            )
            creds = grpc.ssl_channel_credentials(root_certificates=ca_bytes)
            self._channel = grpc.aio.secure_channel(
                self._settings.DB_GRPC_TARGET, creds, options=options
            )
        else:
            self._channel = grpc.aio.insecure_channel(
                self._settings.DB_GRPC_TARGET, options=options
            )

        self._stub = phedron_db_pb2_grpc.PhedronDatabaseServiceStub(self._channel)
        return self._stub

    async def close(self) -> None:
        if self._channel is not None:
            await self._channel.close()
            self._channel = None
            self._stub = None

    async def healthcheck(self) -> dict[str, Any]:
        stub = self._ensure_stub()
        resp = await stub.HealthCheck(
            phedron_db_pb2.HealthCheckRequest(),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return {
            "ok": resp.ok,
            "postgres_status": resp.postgres_status,
            "pool_size": resp.pool_size,
        }

    async def sync_profiles(self, force: bool = False) -> None:
        stub = self._ensure_stub()
        await stub.SyncProfiles(
            phedron_db_pb2.SyncProfilesRequest(force=force),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )

    async def list_area_profiles(self) -> list[AreaProfileData]:
        stub = self._ensure_stub()
        resp = await stub.ListAreaProfiles(
            phedron_db_pb2.ListAreaProfilesRequest(),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return [_area_from_proto(item) for item in resp.profiles]

    async def get_area_profile(self, profile_id: int) -> AreaProfileData | None:
        stub = self._ensure_stub()
        try:
            resp = await stub.GetAreaProfile(
                phedron_db_pb2.GetAreaProfileRequest(id=profile_id),
                timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
            )
            return _area_from_proto(resp)
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return None
            raise

    async def list_business_profiles(self) -> list[BusinessProfileData]:
        stub = self._ensure_stub()
        resp = await stub.ListBusinessProfiles(
            phedron_db_pb2.ListBusinessProfilesRequest(),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return [_business_from_proto(item) for item in resp.profiles]

    async def get_business_profile(
        self, *, profile_id: int | None = None, code: str | None = None
    ) -> BusinessProfileData | None:
        stub = self._ensure_stub()
        try:
            resp = await stub.GetBusinessProfile(
                phedron_db_pb2.GetBusinessProfileRequest(
                    has_id=profile_id is not None,
                    id=profile_id or 0,
                    code=code or "",
                ),
                timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
            )
            return _business_from_proto(resp)
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return None
            raise

    async def list_articles(
        self, *, active_only: bool = False, categories: list[str] | None = None
    ) -> list[ArticleData]:
        stub = self._ensure_stub()
        resp = await stub.ListArticles(
            phedron_db_pb2.ListArticlesRequest(
                active_only=active_only,
                categories=categories or [],
            ),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return [_article_from_proto(item) for item in resp.articles]

    async def list_customers(
        self, *, area_profile_id: int | None = None, limit: int = 50
    ) -> list[CustomerData]:
        stub = self._ensure_stub()
        resp = await stub.ListCustomers(
            phedron_db_pb2.ListCustomersRequest(
                has_area_profile_id=area_profile_id is not None,
                area_profile_id=area_profile_id or 0,
                limit=limit,
            ),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return [_customer_from_proto(item) for item in resp.customers]

    async def pick_eligible_customers(
        self,
        *,
        area_profile_id: int,
        country_code: str,
        allowed_cities: list[str],
        limit: int = 25,
    ) -> list[CustomerData]:
        stub = self._ensure_stub()
        resp = await stub.PickEligibleCustomers(
            phedron_db_pb2.PickEligibleCustomersRequest(
                area_profile_id=area_profile_id,
                country_code=country_code,
                allowed_cities=allowed_cities,
                limit=limit,
            ),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return [_customer_from_proto(item) for item in resp.customers]

    async def create_customer(
        self,
        *,
        external_customer_no: str,
        first_name: str,
        last_name: str,
        email: str,
        phone: str,
        street: str,
        house_number: str,
        postal_code: str,
        city: str,
        country_code: str,
        area_profile_id: int,
    ) -> CustomerData:
        stub = self._ensure_stub()
        resp = await stub.CreateCustomer(
            phedron_db_pb2.CreateCustomerRequest(
                external_customer_no=external_customer_no,
                first_name=first_name,
                last_name=last_name,
                email=email,
                phone=phone,
                street=street,
                house_number=house_number,
                postal_code=postal_code,
                city=city,
                country_code=country_code,
                area_profile_id=area_profile_id,
            ),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return _customer_from_proto(resp)

    async def create_simulation_run(
        self,
        *,
        area_profile_id: int,
        business_profile_id: int | None,
        mode: str,
        concurrency: int,
        existing_customer_ratio: float,
        target_orders: int,
        average_order_lines: int,
        outlier_exceed_percentage: float,
        triggered_by: str,
        status: str = "running",
    ) -> SimulationRunData:
        stub = self._ensure_stub()
        resp = await stub.CreateSimulationRun(
            phedron_db_pb2.CreateSimulationRunRequest(
                area_profile_id=area_profile_id,
                has_business_profile_id=business_profile_id is not None,
                business_profile_id=business_profile_id or 0,
                mode=mode,
                concurrency=concurrency,
                existing_customer_ratio=existing_customer_ratio,
                target_orders=target_orders,
                average_order_lines=average_order_lines,
                outlier_exceed_percentage=outlier_exceed_percentage,
                triggered_by=triggered_by,
                status=status,
            ),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return _run_from_proto(resp)

    async def update_simulation_run_progress(
        self,
        *,
        run_id: UUID,
        completed_orders: int,
        failed_orders: int,
        aborted_orders: int,
        new_customers_created: int,
        existing_customers_reused: int,
        timeslot_adjustments: int,
        status: str,
        event_log: list[dict[str, Any]],
        finished_at: datetime | None,
    ) -> bool:
        stub = self._ensure_stub()
        proto_events = [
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
            for ev in event_log
        ]
        resp = await stub.UpdateSimulationRunProgress(
            phedron_db_pb2.UpdateSimulationRunProgressRequest(
                id=str(run_id),
                completed_orders=completed_orders,
                failed_orders=failed_orders,
                aborted_orders=aborted_orders,
                new_customers_created=new_customers_created,
                existing_customers_reused=existing_customers_reused,
                timeslot_adjustments=timeslot_adjustments,
                status=status,
                event_log=proto_events,
                has_finished_at=finished_at is not None,
                finished_at=finished_at.isoformat() if finished_at is not None else "",
            ),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return resp.updated

    async def get_simulation_run(self, run_id: UUID) -> SimulationRunData | None:
        stub = self._ensure_stub()
        try:
            resp = await stub.GetSimulationRun(
                phedron_db_pb2.GetSimulationRunRequest(id=str(run_id)),
                timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
            )
            return _run_from_proto(resp)
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return None
            raise

    async def list_simulation_runs(self, limit: int = 20) -> list[SimulationRunData]:
        stub = self._ensure_stub()
        resp = await stub.ListSimulationRuns(
            phedron_db_pb2.ListSimulationRunsRequest(limit=limit),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return [_run_from_proto(item) for item in resp.runs]
