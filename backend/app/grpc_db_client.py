from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID
import grpc
from .config import Settings
from .generated import (
    business_profile_pb2,
    phedron_db_pb2,
    phedron_db_pb2_grpc,
    region_profile_pb2,
    region_profile_pb2_grpc,
)
from .models import (
    AllowedCityData,
    AreaProfileData,
    ArticleData,
    BusinessProfileData,
    CustomerAddressData,
    CustomerData,
    GeoLocationData,
    ProfileTypeData,
    SimulationRunData,
    TemperatureContributionData,
)


class CustomerAlreadyExistsError(ValueError):
    """Raised when creating a customer whose customerNo already exists (HTTP 409)."""


class CustomerValidationError(ValueError):
    """Raised when customer payload violates schema/domain rules (HTTP 400)."""


class DatabasePreconditionError(ValueError):
    """Raised when DB admin operation violates state precondition or keyword confirmation (HTTP 409)."""


class DatabaseValidationError(ValueError):
    """Raised when DB admin parameters fail validation (HTTP 400)."""


class SimulationConflictError(RuntimeError):
    """Raised when creating a simulation run conflicts with an active run (HTTP 409 / gRPC ALREADY_EXISTS)."""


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

_PROTO_TO_TEMP_CLASS = {
    business_profile_pb2.AMBIENT: "AMBIENT",
    business_profile_pb2.CHILLED: "CHILLED",
    business_profile_pb2.FROZEN: "FROZEN",
    business_profile_pb2.CONTROLLED_ROOM: "CONTROLLED_ROOM",
    business_profile_pb2.DEEP_FROZEN: "DEEP_FROZEN",
}
_TEMP_CLASS_TO_PROTO = {v: k for k, v in _PROTO_TO_TEMP_CLASS.items()}

_PROTO_TO_ISIC_DIVISION = {
    business_profile_pb2.ISIC_DIVISION_NAME_UNSPECIFIED: "ISIC_DIVISION_NAME_UNSPECIFIED",
    business_profile_pb2.RETAIL: "RETAIL",
    business_profile_pb2.WHOLESALE: "WHOLESALE",
}

_PROTO_TO_CHANNEL_TYPE = {
    business_profile_pb2.CHANNEL_TYPE_UNSPECIFIED: "CHANNEL_TYPE_UNSPECIFIED",
    business_profile_pb2.B2B: "B2B",
    business_profile_pb2.B2C: "B2C",
    business_profile_pb2.OMNI: "OMNI",
}


def _area_from_proto(msg: phedron_db_pb2.AreaProfileMessage) -> AreaProfileData:
    return AreaProfileData(
        id=msg.id,
        code=msg.code,
        name=msg.name,
        locale=msg.locale,
        country_code=msg.country_code,
        default_city=msg.default_city,
        allowed_cities=[
            AllowedCityData(
                name=city.name,
                postal_code_patterns=list(city.postal_code_patterns),
            )
            for city in msg.allowed_cities
        ],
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
    pt = msg.profile_type
    profile_type = ProfileTypeData(
        isic_division_name=_PROTO_TO_ISIC_DIVISION.get(
            pt.isic_division_name, "ISIC_DIVISION_NAME_UNSPECIFIED"
        ),
        isic_division_code=int(pt.isic_division_code),
        isic_subdivision_name=pt.isic_subdivision_name or "",
        isic_subdivision_code=int(pt.isic_subdivision_code),
        channel_type=_PROTO_TO_CHANNEL_TYPE.get(
            pt.channel_type, "CHANNEL_TYPE_UNSPECIFIED"
        ),
    )
    return BusinessProfileData(
        id=msg.id,
        code=msg.code,
        name=msg.name,
        description=msg.description,
        article_categories=list(msg.article_categories),
        average_order_lines=msg.average_order_lines,
        outlier_exceed_percentage=msg.outlier_exceed_percentage,
        config_version=msg.config_version or "1.1",
        profile_type=profile_type,
        temperature_contribution=[
            TemperatureContributionData(
                temperature_class=_PROTO_TO_TEMP_CLASS.get(tc.temperature_class, "AMBIENT"),
                contribution_factor=int(tc.contribution_factor),
            )
            for tc in msg.temperature_contribution
            if tc.contribution_factor > 0
            and tc.temperature_class != business_profile_pb2.TEMPERATURE_CLASS_UNSPECIFIED
        ],
    )


def _address_from_proto(msg: phedron_db_pb2.CustomerAddressMessage) -> CustomerAddressData:
    geo = (
        GeoLocationData(
            latitude=msg.geo_location.latitude,
            longitude=msg.geo_location.longitude,
        )
        if msg.has_geo_location
        else None
    )
    return CustomerAddressData(
        id=msg.id,
        first_name=msg.first_name,
        last_name=msg.last_name or None,
        street=msg.street,
        house_no=msg.house_no,
        postal_code=msg.postal_code,
        place_name=msg.place_name,
        country=msg.country,
        geo_location=geo,
        address_detail=msg.address_detail or None,
        instructions=msg.instructions or None,
    )


def _address_to_proto(addr: CustomerAddressData) -> phedron_db_pb2.CustomerAddressMessage:
    has_geo = addr.geo_location is not None
    return phedron_db_pb2.CustomerAddressMessage(
        id=addr.id or 0,
        first_name=addr.first_name,
        last_name=addr.last_name or "",
        street=addr.street,
        house_no=addr.house_no,
        postal_code=addr.postal_code,
        place_name=addr.place_name,
        country=addr.country,
        has_geo_location=has_geo,
        geo_location=phedron_db_pb2.GeoLocationMessage(
            latitude=addr.geo_location.latitude if addr.geo_location else 0.0,
            longitude=addr.geo_location.longitude if addr.geo_location else 0.0,
        ),
        address_detail=addr.address_detail or "",
        instructions=addr.instructions or "",
    )


def _customer_from_proto(msg: phedron_db_pb2.CustomerMessage) -> CustomerData:
    return CustomerData(
        id=msg.id,
        customer_no=msg.customer_no,
        customer_type=_PROTO_TO_CUSTOMER_TYPE.get(msg.customer_type, "PRIVATE"),
        customer_classification=_PROTO_TO_CLASSIFICATION.get(
            msg.customer_classification, "BX"
        ),
        region_profile=list(msg.region_profile),
        customer_addresses=[_address_from_proto(a) for a in msg.customer_addresses],
        area_profile_id=msg.area_profile_id,
        email=msg.email,
        phone=msg.phone,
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
        temperature_class=_PROTO_TO_TEMP_CLASS.get(msg.temperature_class, "AMBIENT"),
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
    started_dt = datetime.fromisoformat(msg.started_at)
    created_dt = (
        datetime.fromisoformat(msg.created_at)
        if getattr(msg, "created_at", "")
        else started_dt
    )
    raw_created_by = (getattr(msg, "created_by", "") or "").strip()
    temp_items = [
        TemperatureContributionData(
            temperature_class=_PROTO_TO_TEMP_CLASS.get(tc.temperature_class, "AMBIENT"),
            contribution_factor=int(tc.contribution_factor),
        )
        for tc in getattr(msg, "temperature_contribution", [])
        if int(tc.contribution_factor) >= 1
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
        started_at=started_dt,
        finished_at=datetime.fromisoformat(msg.finished_at)
        if msg.has_finished_at and msg.finished_at
        else None,
        created_at=created_dt,
        created_by=raw_created_by or "n/a",
        article_categories=[str(c) for c in getattr(msg, "article_categories", [])],
        temperature_contribution=temp_items,
    )


class DBGrpcClient:
    """Async HTTP/2 gRPC client talking binary Protobuf to the db-grpc PostgreSQL gateway."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._channel: grpc.aio.Channel | None = None
        self._stub: phedron_db_pb2_grpc.PhedronDatabaseServiceStub | None = None
        self._region_stub: region_profile_pb2_grpc.RegionProfileServiceStub | None = None

    def _ensure_channel(self) -> grpc.aio.Channel:
        if self._channel is not None:
            return self._channel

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
            client_cert_path = self._settings.DB_GRPC_TLS_CLIENT_CERT_FILE.strip()
            client_key_path = self._settings.DB_GRPC_TLS_CLIENT_KEY_FILE.strip()
            if client_cert_path or client_key_path:
                if not (
                    client_cert_path
                    and client_key_path
                    and Path(client_cert_path).is_file()
                    and Path(client_key_path).is_file()
                ):
                    raise FileNotFoundError(
                        "Both DB_GRPC_TLS_CLIENT_CERT_FILE and DB_GRPC_TLS_CLIENT_KEY_FILE must exist for gRPC mTLS."
                    )
                creds = grpc.ssl_channel_credentials(
                    root_certificates=ca_bytes,
                    private_key=Path(client_key_path).read_bytes(),
                    certificate_chain=Path(client_cert_path).read_bytes(),
                )
            else:
                creds = grpc.ssl_channel_credentials(root_certificates=ca_bytes)
            self._channel = grpc.aio.secure_channel(
                self._settings.DB_GRPC_TARGET, creds, options=options
            )
        else:
            self._channel = grpc.aio.insecure_channel(
                self._settings.DB_GRPC_TARGET, options=options
            )

        return self._channel

    def _ensure_stub(self) -> phedron_db_pb2_grpc.PhedronDatabaseServiceStub:
        if self._stub is None:
            self._stub = phedron_db_pb2_grpc.PhedronDatabaseServiceStub(self._ensure_channel())
        return self._stub

    def _ensure_region_stub(self) -> region_profile_pb2_grpc.RegionProfileServiceStub:
        if self._region_stub is None:
            self._region_stub = region_profile_pb2_grpc.RegionProfileServiceStub(
                self._ensure_channel()
            )
        return self._region_stub

    async def close(self) -> None:
        if self._channel is not None:
            await self._channel.close()
            self._channel = None
            self._stub = None
            self._region_stub = None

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

    async def get_contract_region_profile(
        self, code: str
    ) -> region_profile_pb2.RegionProfile | None:
        stub = self._ensure_region_stub()
        try:
            resp = await stub.GetRegionProfile(
                region_profile_pb2.GetRegionProfileRequest(code=code),
                timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
            )
            return resp.profile
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return None
            raise

    async def list_contract_region_profiles(
        self, version: str = ""
    ) -> region_profile_pb2.RegionProfileConfig:
        stub = self._ensure_region_stub()
        resp = await stub.ListRegionProfiles(
            region_profile_pb2.ListRegionProfilesRequest(version=version),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return resp.config

    async def upsert_contract_region_profile(
        self, profile: region_profile_pb2.RegionProfile
    ) -> region_profile_pb2.RegionProfile:
        stub = self._ensure_region_stub()
        resp = await stub.UpsertRegionProfile(
            region_profile_pb2.UpsertRegionProfileRequest(profile=profile),
            timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
        )
        return resp.profile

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

    async def get_customer_by_no(self, customer_no: str) -> CustomerData | None:
        stub = self._ensure_stub()
        try:
            resp = await stub.GetCustomerByNo(
                phedron_db_pb2.GetCustomerByNoRequest(customer_no=customer_no),
                timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
            )
            return _customer_from_proto(resp)
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.NOT_FOUND:
                return None
            if exc.code() == grpc.StatusCode.INVALID_ARGUMENT:
                raise CustomerValidationError(exc.details() or "Invalid customerNo") from exc
            raise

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
        customer_no: str,
        customer_type: str,
        customer_classification: str,
        region_profile: list[str] | None = None,
        customer_addresses: list[CustomerAddressData] | None = None,
        area_profile_id: int | None = None,
        email: str = "",
        phone: str = "",
    ) -> CustomerData:
        stub = self._ensure_stub()
        proto_type = _CUSTOMER_TYPE_TO_PROTO.get(customer_type)
        if proto_type is None:
            raise CustomerValidationError(f"Invalid customerType: {customer_type}")
        proto_cls = _CLASSIFICATION_TO_PROTO.get(customer_classification)
        if proto_cls is None:
            raise CustomerValidationError(
                f"Invalid customerClassification: {customer_classification}"
            )

        try:
            resp = await stub.CreateCustomer(
                phedron_db_pb2.CreateCustomerRequest(
                    customer_no=customer_no,
                    customer_type=proto_type,
                    customer_classification=proto_cls,
                    region_profile=region_profile or [],
                    customer_addresses=[
                        _address_to_proto(addr) for addr in (customer_addresses or [])
                    ],
                    has_area_profile_id=area_profile_id is not None,
                    area_profile_id=area_profile_id or 0,
                    email=email,
                    phone=phone,
                ),
                timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
            )
            return _customer_from_proto(resp)
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.ALREADY_EXISTS:
                raise CustomerAlreadyExistsError(
                    exc.details() or f"Customer '{customer_no}' already exists"
                ) from exc
            if exc.code() == grpc.StatusCode.INVALID_ARGUMENT:
                raise CustomerValidationError(
                    exc.details() or "Invalid customer payload"
                ) from exc
            raise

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
        created_by: str = "n/a",
        article_categories: list[str] | None = None,
        temperature_contribution: list[TemperatureContributionData] | None = None,
        idempotency_key: str = "",
        collision_policy: int = 0,
        resource_id: str = "",
    ) -> SimulationRunData:
        stub = self._ensure_stub()
        safe_created_by = (created_by or "").strip()[:128] or "n/a"
        proto_temps = [
            business_profile_pb2.TemperatureContribution(
                temperature_class=_TEMP_CLASS_TO_PROTO.get(
                    tc.temperature_class, business_profile_pb2.AMBIENT
                ),
                contribution_factor=max(1, min(100, int(tc.contribution_factor))),
            )
            for tc in (temperature_contribution or [])
            if int(tc.contribution_factor) >= 1
        ]
        try:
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
                    created_by=safe_created_by,
                    article_categories=[str(c) for c in (article_categories or [])],
                    temperature_contribution=proto_temps,
                    idempotency_key=(idempotency_key or "").strip()[:128],
                    collision_policy=int(collision_policy),
                    resource_id=(resource_id or f"region:{area_profile_id}")[:128],
                ),
                timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
            )
        except grpc.aio.AioRpcError as exc:
            if exc.code() in (grpc.StatusCode.ALREADY_EXISTS, grpc.StatusCode.ABORTED):
                raise SimulationConflictError(
                    exc.details()
                    or f"Another simulation run is already active for region profile {area_profile_id}"
                ) from exc
            raise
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
        started_at: datetime | None = None,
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
                has_started_at=started_at is not None,
                started_at=started_at.isoformat() if started_at is not None else "",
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

    @staticmethod
    def _table_stats_from_proto(items: Any) -> list[dict[str, Any]]:
        return [
            {
                "table_name": item.table_name,
                "table_kind": item.table_kind if item.table_kind in ("master", "operational") else "operational",
                "row_count": int(item.row_count),
                "reorg_eligible_count": int(item.reorg_eligible_count),
                "size_bytes": int(item.size_bytes),
            }
            for item in items
        ]

    async def get_database_status(self, *, retention_days: int = 30) -> dict[str, Any]:
        stub = self._ensure_stub()
        try:
            resp = await stub.GetDatabaseStatus(
                phedron_db_pb2.GetDatabaseStatusRequest(retention_days=retention_days),
                timeout=self._settings.DB_GRPC_TIMEOUT_SECONDS,
            )
            return {
                "is_virgin": bool(resp.is_virgin),
                "confirmation_keyword": resp.confirmation_keyword,
                "articles_ingest_source": resp.articles_ingest_source,
                "articles_ingest_count": int(resp.articles_ingest_count),
                "retention_days": int(resp.retention_days),
                "cutoff_at": datetime.fromisoformat(resp.cutoff_at),
                "tables": self._table_stats_from_proto(resp.tables),
            }
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.INVALID_ARGUMENT:
                raise DatabaseValidationError(exc.details() or "Invalid retention_days parameter") from exc
            raise

    async def initialize_database(
        self, *, force_reinit: bool = False, confirmation_keyword: str = ""
    ) -> dict[str, Any]:
        stub = self._ensure_stub()
        try:
            resp = await stub.InitializeDatabase(
                phedron_db_pb2.InitializeDatabaseRequest(
                    force_reinit=force_reinit,
                    confirmation_keyword=confirmation_keyword,
                ),
                timeout=max(self._settings.DB_GRPC_TIMEOUT_SECONDS, 30.0),
            )
            return {
                "was_virgin": bool(resp.was_virgin),
                "articles_loaded": int(resp.articles_loaded),
                "area_profiles_synced": int(resp.area_profiles_synced),
                "business_profiles_synced": int(resp.business_profiles_synced),
                "cleared_articles": int(resp.cleared_articles),
                "cleared_customers": int(resp.cleared_customers),
                "cleared_customer_addresses": int(resp.cleared_customer_addresses),
                "cleared_simulation_runs": int(resp.cleared_simulation_runs),
                "tables": self._table_stats_from_proto(resp.tables),
            }
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.FAILED_PRECONDITION:
                raise DatabasePreconditionError(
                    exc.details() or "Database confirmation keyword required before re-initialization"
                ) from exc
            if exc.code() == grpc.StatusCode.INVALID_ARGUMENT:
                raise DatabaseValidationError(exc.details() or "Invalid database init request") from exc
            raise

    async def reorganize_database(self, *, retention_days: int = 30) -> dict[str, Any]:
        stub = self._ensure_stub()
        try:
            resp = await stub.ReorganizeDatabase(
                phedron_db_pb2.ReorganizeDatabaseRequest(retention_days=retention_days),
                timeout=max(self._settings.DB_GRPC_TIMEOUT_SECONDS, 60.0),
            )
            return {
                "retention_days": int(resp.retention_days),
                "cutoff_at": datetime.fromisoformat(resp.cutoff_at),
                "deleted_simulation_runs": int(resp.deleted_simulation_runs),
                "deleted_customers": int(resp.deleted_customers),
                "deleted_customer_addresses": int(resp.deleted_customer_addresses),
                "vacuumed": bool(resp.vacuumed),
                "tables": self._table_stats_from_proto(resp.tables),
            }
        except grpc.aio.AioRpcError as exc:
            if exc.code() == grpc.StatusCode.INVALID_ARGUMENT:
                raise DatabaseValidationError(exc.details() or "Invalid retention_days parameter") from exc
            raise
