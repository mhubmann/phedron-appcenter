import asyncio
import copy
import random
from collections import deque
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID
from .collision_control import (
    CollisionConflictError,
    CollisionPolicy,
    UnifiedCollisionController,
    normalize_collision_policy,
)
from .config import Settings
from .customer_service import build_existing_customer_pool, create_new_customer
from .grpc_db_client import DBGrpcClient, SimulationConflictError
from .models import (
    AreaProfileData,
    ArticleData,
    BusinessProfileData,
    CustomerData,
    TemperatureContributionData,
)
from .oms_client import OMSClient, OMSClientError
from .profile_config import choose_basket_articles, sample_order_line_count
from .schemas import (
    OMSCustomerOrderPlanningResponse,
    OMSTimeSlotCapacity,
    TemperatureContributionOut,
)
from .telemetry import get_tracer


def _sanitize_actor_sub(value: str | None) -> str:
    if not isinstance(value, str):
        return "n/a"
    cleaned = value.strip()
    if not cleaned:
        return "n/a"
    return cleaned[:128]


@dataclass
class LiveRunState:
    run_id: UUID
    area_profile_id: int
    area_profile_name: str
    business_profile_id: int | None
    business_profile_name: str | None
    mode: str
    concurrency: int
    existing_customer_ratio: float
    target_orders: int
    average_order_lines: int
    outlier_exceed_percentage: float
    triggered_by: str
    started_at: datetime
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    created_by: str = "n/a"
    article_categories: list[str] = field(default_factory=list)
    temperature_contribution: list[TemperatureContributionData] = field(default_factory=list)
    status: str = "running"
    completed_orders: int = 0
    failed_orders: int = 0
    aborted_orders: int = 0
    new_customers_created: int = 0
    existing_customers_reused: int = 0
    timeslot_adjustments: int = 0
    finished_at: datetime | None = None
    event_log: list[dict[str, Any]] = field(default_factory=list)
    cancelled: bool = False
    collision_policy: str = "queue"

    def append_event(
        self,
        *,
        shopper_id: int,
        customer_no: str,
        reservation_no: str | None,
        action: str,
        reason: str,
        detail: str,
    ) -> None:
        self.event_log.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "shopper_id": shopper_id,
                "customer_no": customer_no,
                "reservation_no": reservation_no,
                "action": action,
                "reason": reason,
                "detail": detail,
            }
        )
        if len(self.event_log) > 250:
            self.event_log = self.event_log[-250:]


def _contact_payload(customer: CustomerData, profile: AreaProfileData) -> dict[str, Any]:
    primary = customer.customer_addresses[0] if customer.customer_addresses else None
    return {
        "contactNo": customer.customer_no,
        "firstName": primary.first_name if primary else "Customer",
        "lastName": (primary.last_name or "") if primary else "",
        "country": primary.country if primary else profile.country_code,
        "postalCode": primary.postal_code if primary else "",
        "houseNumber": primary.house_no if primary else "1",
        "placeName": primary.place_name if primary else profile.default_city,
        "street": primary.street if primary else "",
        "emailAddress": customer.email,
        "phoneNumber": customer.phone,
    }


def _build_order_line(client_no: str, line_index: int, article: ArticleData, qty: int) -> dict[str, Any]:
    return {
        "customerOrderLineNo": str(line_index),
        "article": {
            "clientNo": client_no,
            "articleNo": article.sku,
            "description": article.name,
            "packUnitNo": article.pack_unit_no,
        },
        "quantity": {
            "quantity": float(qty),
            "uom": article.uom,
        },
        "customerOrderLineOptions": {},
    }


def _eligible_timeslots(slots: list[OMSTimeSlotCapacity]) -> list[OMSTimeSlotCapacity]:
    eligible = [slot for slot in slots if slot.available]
    return sorted(eligible, key=lambda s: s.timeSlotFrom)


def _to_selected_timeslot(slot: OMSTimeSlotCapacity) -> dict[str, Any]:
    return {
        "regionTimeSlotNo": slot.regionTimeSlotNo,
        "timeSlotFrom": slot.timeSlotFrom,
        "timeSlotTo": slot.timeSlotTo,
    }


@dataclass
class _QueuedJobEntry:
    state: LiveRunState
    profile: AreaProfileData
    business_profile: BusinessProfileData
    articles: list[ArticleData]


class SimulationManager:
    def __init__(
        self,
        settings: Settings,
        oms_client: OMSClient,
        db_client: DBGrpcClient,
        collision_controller: UnifiedCollisionController | None = None,
    ) -> None:
        self._settings = settings
        self._oms_client = oms_client
        self._db_client = db_client
        self._collision_controller = collision_controller or UnifiedCollisionController.from_settings(
            settings
        )
        self._runs: dict[UUID, LiveRunState] = {}
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
        self._region_locks: dict[int, asyncio.Lock] = {}
        self._active_by_region: dict[int, UUID] = {}
        self._queues_by_region: dict[int, deque[_QueuedJobEntry]] = {}
        self._queued_lookup: dict[UUID, _QueuedJobEntry] = {}
        self._state_lock = asyncio.Lock()
        self._scheduler_task: asyncio.Task[None] | None = None

    @property
    def collision_controller(self) -> UnifiedCollisionController:
        return self._collision_controller

    def _get_region_lock(self, area_profile_id: int) -> asyncio.Lock:
        lock = self._region_locks.get(area_profile_id)
        if lock is None:
            lock = asyncio.Lock()
            self._region_locks[area_profile_id] = lock
        return lock

    def has_active_simulations(self) -> bool:
        return any(run.status in ("queued", "running") for run in self._runs.values())

    def get_queue_position(self, run_id: UUID) -> int | None:
        entry = self._queued_lookup.get(run_id)
        if entry is None or entry.state.status != "queued":
            return None
        queue = self._queues_by_region.get(entry.state.area_profile_id)
        if not queue:
            return None
        for idx, queued in enumerate(queue, start=1):
            if queued.state.run_id == run_id:
                return idx
        return None

    def get_queued_count(self, area_profile_id: int | None = None) -> int:
        if area_profile_id is not None:
            queue = self._queues_by_region.get(area_profile_id)
            return sum(1 for item in queue if item.state.status == "queued") if queue else 0
        return sum(
            1
            for queue in self._queues_by_region.values()
            for item in queue
            if item.state.status == "queued"
        )

    async def start_simulation(
        self,
        *,
        area_profile_id: int,
        business_profile_id: int | None = None,
        target_orders: int,
        existing_customer_ratio: float,
        concurrency: int,
        mode: str,
        article_categories: list[str] | None = None,
        average_order_lines: int | None = None,
        outlier_exceed_percentage: float | None = None,
        temperature_contribution: list[TemperatureContributionOut] | None = None,
        triggered_by: str = "manual",
        created_by: str = "n/a",
        collision_policy: CollisionPolicy | str | int | None = None,
        idempotency_key: str | None = None,
        lock_timeout_seconds: float | None = None,
    ) -> LiveRunState:
        state, _policy, _dedup = await self.start_simulation_intent(
            area_profile_id=area_profile_id,
            business_profile_id=business_profile_id,
            target_orders=target_orders,
            existing_customer_ratio=existing_customer_ratio,
            concurrency=concurrency,
            mode=mode,
            article_categories=article_categories,
            average_order_lines=average_order_lines,
            outlier_exceed_percentage=outlier_exceed_percentage,
            temperature_contribution=temperature_contribution,
            triggered_by=triggered_by,
            created_by=created_by,
            collision_policy=collision_policy,
            idempotency_key=idempotency_key,
            lock_timeout_seconds=lock_timeout_seconds,
        )
        return state

    async def start_simulation_intent(
        self,
        *,
        area_profile_id: int,
        business_profile_id: int | None = None,
        target_orders: int,
        existing_customer_ratio: float,
        concurrency: int,
        mode: str,
        article_categories: list[str] | None = None,
        average_order_lines: int | None = None,
        outlier_exceed_percentage: float | None = None,
        temperature_contribution: list[TemperatureContributionOut] | None = None,
        triggered_by: str = "manual",
        created_by: str = "n/a",
        collision_policy: CollisionPolicy | str | int | None = None,
        idempotency_key: str | None = None,
        lock_timeout_seconds: float | None = None,
    ) -> tuple[LiveRunState, CollisionPolicy, bool]:
        effective_policy = normalize_collision_policy(
            collision_policy, default=self._collision_controller.default_policy
        )
        await self._db_client.sync_profiles()

        profile = await self._db_client.get_area_profile(area_profile_id)
        if profile is None:
            raise ValueError(f"Region profile {area_profile_id} not found")

        if target_orders < 1:
            raise ValueError("target_orders must be at least 1")
        if profile.max_orders is not None and profile.max_orders == 0:
            raise ValueError(
                f"Region profile {profile.name} currently sets max_orders=0 (orders disabled)."
            )
        if profile.max_orders is not None and target_orders > profile.max_orders:
            raise ValueError(
                f"target_orders ({target_orders}) exceeds region profile {profile.name} limit of {profile.max_orders}"
            )

        if not (profile.min_concurrency <= concurrency <= profile.max_concurrency):
            raise ValueError(
                f"concurrency ({concurrency}) must be between {profile.min_concurrency} and {profile.max_concurrency} for region profile {profile.name}"
            )

        if business_profile_id is not None:
            business_profile = await self._db_client.get_business_profile(profile_id=business_profile_id)
        else:
            business_profile = await self._db_client.get_business_profile(
                code=self._settings.SCHEDULER_BUSINESS_PROFILE_CODE
            )
            if business_profile is None:
                business_profile = await self._db_client.get_business_profile()

        if business_profile is None:
            raise ValueError("Business profile not found")

        default_categories = list(business_profile.article_categories or [])
        if article_categories is not None:
            allowed_category_set = set(default_categories)
            invalid_categories = [c for c in article_categories if c not in allowed_category_set]
            if invalid_categories:
                raise ValueError(
                    f"Article categories {invalid_categories} are not part of business profile {business_profile.name}"
                )
            categories = list(dict.fromkeys(article_categories))
        else:
            categories = default_categories

        if not categories:
            raise ValueError("At least one article category must be enabled")

        articles = await self._db_client.list_articles(active_only=True, categories=categories)
        if not articles:
            raise ValueError(
                f"No active articles match business profile {business_profile.name} categories ({categories})"
            )

        if average_order_lines is not None and average_order_lines < 1:
            raise ValueError("average_order_lines must be at least 1")
        avg_lines = max(
            1,
            int(
                average_order_lines
                if average_order_lines is not None
                else business_profile.average_order_lines
            ),
        )

        if outlier_exceed_percentage is not None and outlier_exceed_percentage < 0:
            raise ValueError("outlier_exceed_percentage must be non-negative")
        outlier_pct = float(
            outlier_exceed_percentage
            if outlier_exceed_percentage is not None
            else business_profile.outlier_exceed_percentage
        )

        if temperature_contribution is not None:
            allowed_temp_classes = {
                tc.temperature_class for tc in (business_profile.temperature_contribution or [])
            }
            invalid_temps = [
                tc.temperature_class
                for tc in temperature_contribution
                if tc.temperature_class not in allowed_temp_classes
            ]
            if invalid_temps:
                raise ValueError(
                    f"Temperature classes {invalid_temps} are not part of business profile {business_profile.name}"
                )
            total_temp_weight = sum(int(tc.contribution_factor) for tc in temperature_contribution)
            if total_temp_weight > 100:
                raise ValueError(
                    f"Sum of enabled temperature contribution factors ({total_temp_weight}) cannot exceed 100"
                )
            effective_temp_contributions = [
                TemperatureContributionData(
                    temperature_class=tc.temperature_class,
                    contribution_factor=int(tc.contribution_factor),
                )
                for tc in temperature_contribution
            ]
        else:
            effective_temp_contributions = list(business_profile.temperature_contribution or [])

        safe_created_by = _sanitize_actor_sub(created_by)
        resource_id = f"region:{profile.id}"

        async def _create_or_enqueue() -> LiveRunState:
            # Consistent lock order: collision controller (outer) -> local region lock (inner).
            region_lock = self._get_region_lock(profile.id)
            async with region_lock:
                is_region_busy = profile.id in self._active_by_region
                if is_region_busy and effective_policy is CollisionPolicy.SINGLE_WINNER:
                    raise CollisionConflictError(
                        f"Region profile '{profile.name}' already has an active simulation run "
                        f"and collision policy is SINGLE_WINNER.",
                        resource_id=resource_id,
                    )

                initial_status = "queued" if is_region_busy else "running"
                try:
                    run = await self._db_client.create_simulation_run(
                        area_profile_id=profile.id,
                        business_profile_id=business_profile.id,
                        mode=mode,
                        concurrency=concurrency,
                        existing_customer_ratio=existing_customer_ratio,
                        target_orders=target_orders,
                        average_order_lines=avg_lines,
                        outlier_exceed_percentage=outlier_pct,
                        triggered_by=triggered_by,
                        status=initial_status,
                        created_by=safe_created_by,
                        article_categories=categories,
                        temperature_contribution=effective_temp_contributions,
                        idempotency_key=idempotency_key or "",
                        collision_policy=int(effective_policy),
                        resource_id=resource_id,
                    )
                except SimulationConflictError as exc:
                    raise CollisionConflictError(
                        str(exc),
                        resource_id=resource_id,
                    ) from exc

                now_utc = datetime.now(timezone.utc)
                live_state = LiveRunState(
                    run_id=run.id,
                    area_profile_id=profile.id,
                    area_profile_name=profile.name,
                    business_profile_id=business_profile.id,
                    business_profile_name=business_profile.name,
                    mode=mode,
                    concurrency=concurrency,
                    existing_customer_ratio=existing_customer_ratio,
                    target_orders=target_orders,
                    average_order_lines=avg_lines,
                    outlier_exceed_percentage=outlier_pct,
                    triggered_by=triggered_by,
                    started_at=run.started_at or now_utc,
                    created_at=run.created_at or run.started_at or now_utc,
                    created_by=safe_created_by,
                    article_categories=list(categories),
                    temperature_contribution=effective_temp_contributions,
                    status=initial_status,
                    collision_policy=effective_policy.wire_name,
                )
                self._runs[run.id] = live_state

                if is_region_busy:
                    queue = self._queues_by_region.setdefault(profile.id, deque())
                    entry = _QueuedJobEntry(
                        state=live_state,
                        profile=profile,
                        business_profile=business_profile,
                        articles=articles,
                    )
                    queue.append(entry)
                    self._queued_lookup[run.id] = entry
                    position = len(queue)
                    live_state.append_event(
                        shopper_id=0,
                        customer_no="-",
                        reservation_no=None,
                        action="JOB_QUEUED",
                        reason="OK",
                        detail=(
                            f"Region profile {profile.name} already has an active job. "
                            f"Queued at position #{position}."
                        ),
                    )
                    try:
                        await self._persist_progress(live_state)
                    except Exception:
                        pass
                    return live_state

                self._active_by_region[profile.id] = run.id
                task = asyncio.create_task(
                    self._execute_run(live_state, profile, business_profile, articles)
                )
                self._tasks[run.id] = task
                return live_state

        outcome = await self._collision_controller.execute(
            resource_id=resource_id,
            policy=effective_policy,
            owner_scope=safe_created_by,
            idempotency_key=idempotency_key,
            lock_timeout_seconds=lock_timeout_seconds,
            action=_create_or_enqueue,
            serialize=lambda st: {
                "run_id": str(st.run_id),
                "collision_policy": effective_policy.wire_name,
            },
        )

        if outcome.deduplicated and outcome.cached_payload:
            cached_run_id_raw = str(outcome.cached_payload.get("run_id") or "")
            try:
                cached_uuid = UUID(cached_run_id_raw)
            except ValueError:
                cached_uuid = None
            if cached_uuid is not None:
                existing_live = self._runs.get(cached_uuid)
                if existing_live is not None:
                    return existing_live, outcome.policy, True
                db_run = await self._db_client.get_simulation_run(cached_uuid)
                if db_run is not None:
                    now_utc = datetime.now(timezone.utc)
                    hydrated = LiveRunState(
                        run_id=db_run.id,
                        area_profile_id=db_run.area_profile_id,
                        area_profile_name=db_run.area_profile_name or profile.name,
                        business_profile_id=db_run.business_profile_id,
                        business_profile_name=db_run.business_profile_name,
                        mode=db_run.mode,
                        concurrency=db_run.concurrency,
                        existing_customer_ratio=db_run.existing_customer_ratio,
                        target_orders=db_run.target_orders,
                        average_order_lines=db_run.average_order_lines,
                        outlier_exceed_percentage=db_run.outlier_exceed_percentage,
                        triggered_by=db_run.triggered_by,
                        started_at=db_run.started_at or now_utc,
                        created_at=db_run.created_at or db_run.started_at or now_utc,
                        created_by=db_run.created_by or "n/a",
                        article_categories=list(db_run.article_categories or []),
                        temperature_contribution=list(db_run.temperature_contribution or []),
                        status=db_run.status,
                        completed_orders=db_run.completed_orders,
                        failed_orders=db_run.failed_orders,
                        aborted_orders=db_run.aborted_orders,
                        new_customers_created=db_run.new_customers_created,
                        existing_customers_reused=db_run.existing_customers_reused,
                        timeslot_adjustments=db_run.timeslot_adjustments,
                        finished_at=db_run.finished_at,
                        event_log=list(db_run.event_log or []),
                        collision_policy=str(
                            outcome.cached_payload.get("collision_policy") or effective_policy.wire_name
                        ),
                    )
                    return hydrated, outcome.policy, True

        return outcome.value, outcome.policy, outcome.deduplicated

    def get_live_state(self, run_id: UUID) -> LiveRunState | None:
        return self._runs.get(run_id)

    async def cancel_simulation(
        self,
        run_id: UUID,
        *,
        actor_sub: str = "n/a",
        is_admin: bool = False,
        is_operator: bool = False,
    ) -> Literal["cancelling", "cancelled", "not_found", "forbidden"]:
        actor = _sanitize_actor_sub(actor_sub)
        state = self._runs.get(run_id)
        if state is None:
            db_run = await self._db_client.get_simulation_run(run_id)
            if db_run is None or db_run.status != "queued":
                return "not_found"
            owner = _sanitize_actor_sub(db_run.created_by)
            if not (is_admin or (actor != "n/a" and owner == actor)):
                return "forbidden"
            now_utc = datetime.now(timezone.utc)
            events = list(db_run.event_log or [])
            events.append(
                {
                    "timestamp": now_utc.isoformat(),
                    "shopper_id": 0,
                    "customer_no": "-",
                    "reservation_no": None,
                    "action": "JOB_CANCELLED_FROM_QUEUE",
                    "reason": "ADMIN_CANCELLED" if is_admin and owner != actor else "OWNER_CANCELLED",
                    "detail": "Queued job aborted before execution started.",
                }
            )
            await self._db_client.update_simulation_run_progress(
                run_id=db_run.id,
                completed_orders=db_run.completed_orders,
                failed_orders=db_run.failed_orders,
                aborted_orders=db_run.aborted_orders,
                new_customers_created=db_run.new_customers_created,
                existing_customers_reused=db_run.existing_customers_reused,
                timeslot_adjustments=db_run.timeslot_adjustments,
                status="cancelled",
                event_log=events[-100:],
                finished_at=now_utc,
            )
            return "cancelled"

        region_lock = self._get_region_lock(state.area_profile_id)
        async with region_lock:
            if state.status == "queued":
                if not (is_admin or (actor != "n/a" and state.created_by == actor)):
                    return "forbidden"
                queue = self._queues_by_region.get(state.area_profile_id)
                if queue is not None:
                    self._queues_by_region[state.area_profile_id] = deque(
                        item for item in queue if item.state.run_id != run_id
                    )
                self._queued_lookup.pop(run_id, None)
                state.cancelled = True
                state.status = "cancelled"
                state.finished_at = datetime.now(timezone.utc)
                state.append_event(
                    shopper_id=0,
                    customer_no="-",
                    reservation_no=None,
                    action="JOB_CANCELLED_FROM_QUEUE",
                    reason=(
                        "ADMIN_CANCELLED"
                        if is_admin and state.created_by != actor
                        else "OWNER_CANCELLED"
                    ),
                    detail="Queued job aborted before execution started.",
                )
                try:
                    await self._persist_progress(state)
                except Exception:
                    pass
                return "cancelled"

            if state.status == "running":
                if not (
                    is_admin
                    or (actor != "n/a" and state.created_by == actor)
                    or (state.created_by == "n/a" and is_operator)
                ):
                    return "forbidden"
                state.cancelled = True
                task = self._tasks.get(run_id)
                if task and not task.done():
                    task.cancel()
                return "cancelling"

            return "not_found"

    async def _promote_next_for_region(self, area_profile_id: int, finished_run_id: UUID) -> None:
        region_lock = self._get_region_lock(area_profile_id)
        async with region_lock:
            if self._active_by_region.get(area_profile_id) == finished_run_id:
                self._active_by_region.pop(area_profile_id, None)
            self._tasks.pop(finished_run_id, None)

            if area_profile_id in self._active_by_region:
                return

            queue = self._queues_by_region.get(area_profile_id)
            while queue:
                next_entry = queue.popleft()
                self._queued_lookup.pop(next_entry.state.run_id, None)
                if next_entry.state.cancelled or next_entry.state.status != "queued":
                    continue

                now_utc = datetime.now(timezone.utc)
                next_entry.state.status = "running"
                next_entry.state.started_at = now_utc
                next_entry.state.append_event(
                    shopper_id=0,
                    customer_no="-",
                    reservation_no=None,
                    action="JOB_DEQUEUED_STARTED",
                    reason="OK",
                    detail=(
                        f"Previous job completed for {next_entry.profile.name}; "
                        f"starting queued job now."
                    ),
                )
                try:
                    await self._persist_progress(next_entry.state, started_at=now_utc)
                except Exception as exc:
                    next_entry.state.status = "failed"
                    next_entry.state.finished_at = datetime.now(timezone.utc)
                    next_entry.state.append_event(
                        shopper_id=0,
                        customer_no="-",
                        reservation_no=None,
                        action="RUN_ERROR",
                        reason="INTERNAL_ERROR",
                        detail=f"Failed to start queued job: {exc}",
                    )
                    try:
                        await self._persist_progress(next_entry.state)
                    except Exception:
                        pass
                    continue

                self._active_by_region[area_profile_id] = next_entry.state.run_id
                task = asyncio.create_task(
                    self._execute_run(
                        next_entry.state,
                        next_entry.profile,
                        next_entry.business_profile,
                        next_entry.articles,
                    )
                )
                self._tasks[next_entry.state.run_id] = task
                break

    async def _think_delay(self, mode: str) -> None:
        if mode == "normal":
            await asyncio.sleep(random.uniform(2.0, 12.0))
        elif mode == "slow":
            await asyncio.sleep(random.uniform(12.0, 30.0))

    async def _persist_progress(
        self, state: LiveRunState, *, started_at: datetime | None = None
    ) -> None:
        await self._db_client.update_simulation_run_progress(
            run_id=state.run_id,
            completed_orders=state.completed_orders,
            failed_orders=state.failed_orders,
            aborted_orders=state.aborted_orders,
            new_customers_created=state.new_customers_created,
            existing_customers_reused=state.existing_customers_reused,
            timeslot_adjustments=state.timeslot_adjustments,
            status=state.status,
            event_log=state.event_log[-100:],
            finished_at=state.finished_at,
            started_at=started_at,
        )

    async def _execute_run(
        self,
        state: LiveRunState,
        profile: AreaProfileData,
        business_profile: BusinessProfileData,
        articles: list[ArticleData],
    ) -> None:
        semaphore = asyncio.Semaphore(state.concurrency)
        tracer = get_tracer("phedron.simulation")
        run_span_cm = (
            tracer.start_as_current_span("simulation.run") if tracer is not None else nullcontext()
        )

        with run_span_cm as span:
            if span is not None:
                span.set_attribute("simulation.run_id", str(state.run_id))
                span.set_attribute("simulation.area_profile_id", state.area_profile_id)
                span.set_attribute("simulation.target_orders", state.target_orders)
                span.set_attribute("simulation.concurrency", state.concurrency)
                span.set_attribute("simulation.mode", state.mode)
                span.set_attribute("simulation.triggered_by", state.triggered_by)

            try:
                existing_pool = await build_existing_customer_pool(
                    self._db_client,
                    profile,
                    state.target_orders,
                    state.existing_customer_ratio,
                )
                if span is not None:
                    span.set_attribute("simulation.shortfall", existing_pool.shortfall)
                    span.set_attribute("simulation.existing_available", existing_pool.available_existing)

                if existing_pool.shortfall > 0:
                    requested_pct = int(round(state.existing_customer_ratio * 100))
                    new_customers_planned = state.target_orders - existing_pool.available_existing
                    if existing_pool.available_existing == 0:
                        detail = (
                            f"Requested {existing_pool.desired_existing} existing customers "
                            f"({requested_pct}% of {state.target_orders} orders), but 0 eligible "
                            f"customers were found in the database. Fulfilling all "
                            f"{new_customers_planned} orders with newly generated customers."
                        )
                    else:
                        detail = (
                            f"Requested {existing_pool.desired_existing} existing customers "
                            f"({requested_pct}% of {state.target_orders} orders), but only "
                            f"{existing_pool.available_existing} eligible customers are available "
                            f"in the database. Using all {existing_pool.available_existing} "
                            f"available customers and fulfilling the remaining "
                            f"{new_customers_planned} orders with newly generated customers."
                        )
                    async with self._state_lock:
                        state.append_event(
                            shopper_id=0,
                            customer_no="-",
                            reservation_no=None,
                            action="CUSTOMER_POOL_GUARDRAIL",
                            reason="OK",
                            detail=detail,
                        )
                    await self._persist_progress(state)

                assigned_existing: dict[int, CustomerData] = {}
                if existing_pool.customers:
                    chosen_slots = random.sample(
                        range(1, state.target_orders + 1),
                        k=len(existing_pool.customers),
                    )
                    assigned_existing = dict(zip(chosen_slots, existing_pool.customers))

                async def bounded_shopper(shopper_idx: int) -> None:
                    async with semaphore:
                        if state.cancelled:
                            return
                        await self._run_virtual_shopper(
                            shopper_idx,
                            state,
                            profile,
                            business_profile,
                            articles,
                            preselected_existing=assigned_existing.get(shopper_idx),
                        )

                shoppers = [bounded_shopper(idx + 1) for idx in range(state.target_orders)]
                await asyncio.gather(*shoppers)
                state.status = "cancelled" if state.cancelled else "completed"
            except asyncio.CancelledError:
                state.status = "cancelled"
            except Exception as exc:
                state.status = "failed"
                if span is not None:
                    span.record_exception(exc)
                state.append_event(
                    shopper_id=0,
                    customer_no="-",
                    reservation_no=None,
                    action="RUN_ERROR",
                    reason="INTERNAL_ERROR",
                    detail=str(exc),
                )
            finally:
                if span is not None:
                    span.set_attribute("simulation.status", state.status)
                    span.set_attribute("simulation.completed_orders", state.completed_orders)
                    span.set_attribute("simulation.failed_orders", state.failed_orders)
                    span.set_attribute("simulation.aborted_orders", state.aborted_orders)
                    span.set_attribute("simulation.existing_reused", state.existing_customers_reused)
                    span.set_attribute("simulation.new_created", state.new_customers_created)
                state.finished_at = datetime.now(timezone.utc)
                try:
                    await self._persist_progress(state)
                finally:
                    await self._promote_next_for_region(profile.id, finished_run_id=state.run_id)

    async def _abort_reservation(
        self,
        *,
        state: LiveRunState,
        shopper_id: int,
        customer_no: str,
        reservation_no: str,
        detail: str,
    ) -> None:
        try:
            abort_resp = await self._oms_client.reservation_abort(reservation_no=reservation_no)
            reason = abort_resp.reason
        except Exception as exc:
            reason = f"ABORT_ERROR: {exc}"

        async with self._state_lock:
            state.aborted_orders += 1
            state.append_event(
                shopper_id=shopper_id,
                customer_no=customer_no,
                reservation_no=reservation_no,
                action="RESERVATION_ABORT",
                reason=reason,
                detail=detail,
            )

    async def _run_virtual_shopper(
        self,
        shopper_id: int,
        state: LiveRunState,
        profile: AreaProfileData,
        business_profile: BusinessProfileData,
        articles: list[ArticleData],
        preselected_existing: CustomerData | None = None,
    ) -> None:
        tracer = get_tracer("phedron.simulation")
        shopper_span_cm = (
            tracer.start_as_current_span("simulation.shopper") if tracer is not None else nullcontext()
        )
        with shopper_span_cm as span:
            if span is not None:
                span.set_attribute("simulation.run_id", str(state.run_id))
                span.set_attribute("simulation.shopper_id", shopper_id)
                span.set_attribute("simulation.area_profile_id", state.area_profile_id)
                span.set_attribute("simulation.customer_reused", preselected_existing is not None)
            await self._run_virtual_shopper_impl(
                shopper_id=shopper_id,
                state=state,
                profile=profile,
                business_profile=business_profile,
                articles=articles,
                preselected_existing=preselected_existing,
            )

    async def _run_virtual_shopper_impl(
        self,
        shopper_id: int,
        state: LiveRunState,
        profile: AreaProfileData,
        business_profile: BusinessProfileData,
        articles: list[ArticleData],
        preselected_existing: CustomerData | None = None,
    ) -> None:
        channel_type = (
            business_profile.profile_type.channel_type
            if business_profile.profile_type is not None
            else None
        )
        if preselected_existing is not None:
            customer = preselected_existing
            reused = True
        else:
            customer = await create_new_customer(
                self._db_client,
                profile,
                channel_type=channel_type,
            )
            reused = False

        async with self._state_lock:
            if reused:
                state.existing_customers_reused += 1
            else:
                state.new_customers_created += 1

        contact = _contact_payload(customer, profile)
        customer_no = customer.customer_no
        primary_addr = customer.customer_addresses[0] if customer.customer_addresses else None
        display_city = primary_addr.place_name if primary_addr else profile.default_city
        display_postal = primary_addr.postal_code if primary_addr else "-"

        basket_size = sample_order_line_count(
            state.average_order_lines,
            float(state.outlier_exceed_percentage),
        )
        chosen_articles = choose_basket_articles(
            articles,
            basket_size,
            state.temperature_contribution,
        )
        planned_lines = [
            _build_order_line(
                self._settings.OMS_CLIENT_NO,
                idx + 1,
                art,
                random.randint(1, 4),
            )
            for idx, art in enumerate(chosen_articles)
        ]

        current_lines: list[dict[str, Any]] = [planned_lines[0]]
        selected_timeslot: dict[str, Any] | None = None
        reservation_no: str | None = None

        try:
            # 1st Call: Without selectedTimeSlot and without reservationNo (OMS REST/JSON)
            resp: OMSCustomerOrderPlanningResponse = await self._oms_client.customer_order_planning(
                customer_no=customer_no,
                recipient_contact=contact,
                order_lines=current_lines,
                selected_timeslot=None,
                reservation_no=None,
            )

            if resp.reason == "OK" and resp.reservationNo:
                reservation_no = resp.reservationNo
            elif resp.reason == "ALTERNATIVE_TIMESLOTS":
                eligible = _eligible_timeslots(resp.alternativeTimeSlots)
                if not eligible:
                    async with self._state_lock:
                        state.aborted_orders += 1
                        state.append_event(
                            shopper_id=shopper_id,
                            customer_no=customer_no,
                            reservation_no=None,
                            action="ABANDON_NO_TIMESLOT",
                            reason=resp.reason,
                            detail="Initial discovery returned no eligible delivery timeslots.",
                        )
                    await self._persist_progress(state)
                    return

                earliest = eligible[0]
                selected_timeslot = _to_selected_timeslot(earliest)

                await self._think_delay(state.mode)

                # 2nd Call: With earliest eligible selectedTimeSlot, still no reservationNo
                resp = await self._oms_client.customer_order_planning(
                    customer_no=customer_no,
                    recipient_contact=contact,
                    order_lines=current_lines,
                    selected_timeslot=selected_timeslot,
                    reservation_no=None,
                )

                attempts = 0
                while resp.reason == "ALTERNATIVE_TIMESLOTS" and attempts < 2:
                    attempts += 1
                    retry_eligible = _eligible_timeslots(resp.alternativeTimeSlots)
                    if not retry_eligible:
                        break
                    selected_timeslot = _to_selected_timeslot(retry_eligible[0])
                    resp = await self._oms_client.customer_order_planning(
                        customer_no=customer_no,
                        recipient_contact=contact,
                        order_lines=current_lines,
                        selected_timeslot=selected_timeslot,
                        reservation_no=None,
                    )

                if resp.reason != "OK" or not resp.reservationNo:
                    async with self._state_lock:
                        state.aborted_orders += 1
                        state.append_event(
                            shopper_id=shopper_id,
                            customer_no=customer_no,
                            reservation_no=resp.reservationNo,
                            action="ABANDON_LOCK_FAILED",
                            reason=resp.reason,
                            detail=resp.errorInformation or "Could not acquire initial reservation.",
                        )
                    await self._persist_progress(state)
                    return

                reservation_no = resp.reservationNo
                async with self._state_lock:
                    state.append_event(
                        shopper_id=shopper_id,
                        customer_no=customer_no,
                        reservation_no=reservation_no,
                        action="RESERVATION_ACQUIRED",
                        reason=resp.reason,
                        detail=(
                            f"Locked slot {selected_timeslot['regionTimeSlotNo']} "
                            f"({display_city} {display_postal} · target {len(planned_lines)} {business_profile.name} lines)."
                        ),
                    )
            else:
                async with self._state_lock:
                    state.failed_orders += 1
                    state.append_event(
                        shopper_id=shopper_id,
                        customer_no=customer_no,
                        reservation_no=None,
                        action="PLANNING_REJECTED",
                        reason=resp.reason,
                        detail=resp.errorInformation or "Initial planning failed.",
                    )
                await self._persist_progress(state)
                return

            # Ongoing Shopping Loop (lines 2..N) — reservationNo must be included in every call
            for next_line in planned_lines[1:]:
                if state.cancelled:
                    await self._abort_reservation(
                        state=state,
                        shopper_id=shopper_id,
                        customer_no=customer_no,
                        reservation_no=reservation_no,
                        detail="Simulation cancelled by operator.",
                    )
                    await self._persist_progress(state)
                    return

                await self._think_delay(state.mode)

                previous_lines = copy.deepcopy(current_lines)
                current_lines.append(next_line)

                resp = await self._oms_client.customer_order_planning(
                    customer_no=customer_no,
                    recipient_contact=contact,
                    order_lines=current_lines,
                    selected_timeslot=selected_timeslot,
                    reservation_no=reservation_no,
                )

                if resp.reservationNo:
                    reservation_no = resp.reservationNo

                if resp.reason == "ALTERNATIVE_TIMESLOTS":
                    async with self._state_lock:
                        state.timeslot_adjustments += 1

                    alt_eligible = _eligible_timeslots(resp.alternativeTimeSlots)
                    choices: list[str] = ["abort"]
                    if len(current_lines) > 1:
                        choices.append("undo")
                    if alt_eligible:
                        choices.append("switch")

                    decision = random.choice(choices)

                    if decision == "undo":
                        current_lines = previous_lines
                        undo_resp = await self._oms_client.customer_order_planning(
                            customer_no=customer_no,
                            recipient_contact=contact,
                            order_lines=current_lines,
                            selected_timeslot=selected_timeslot,
                            reservation_no=reservation_no,
                        )
                        async with self._state_lock:
                            state.append_event(
                                shopper_id=shopper_id,
                                customer_no=customer_no,
                                reservation_no=reservation_no,
                                action="TIMESLOT_UNDO_LINE",
                                reason=undo_resp.reason,
                                detail=f"Reverted line addition to keep slot {selected_timeslot['regionTimeSlotNo'] if selected_timeslot else '-'}.",
                            )
                        if undo_resp.reason != "OK":
                            await self._abort_reservation(
                                state=state,
                                shopper_id=shopper_id,
                                customer_no=customer_no,
                                reservation_no=reservation_no,
                                detail=f"Undo recovery returned {undo_resp.reason}; aborting reservation.",
                            )
                            await self._persist_progress(state)
                            return

                    elif decision == "switch":
                        chosen_alt = alt_eligible[0]
                        selected_timeslot = _to_selected_timeslot(chosen_alt)
                        switch_resp = await self._oms_client.customer_order_planning(
                            customer_no=customer_no,
                            recipient_contact=contact,
                            order_lines=current_lines,
                            selected_timeslot=selected_timeslot,
                            reservation_no=reservation_no,
                        )
                        async with self._state_lock:
                            state.append_event(
                                shopper_id=shopper_id,
                                customer_no=customer_no,
                                reservation_no=reservation_no,
                                action="TIMESLOT_SWITCHED",
                                reason=switch_resp.reason,
                                detail=f"Switched to alternative slot {chosen_alt.regionTimeSlotNo}.",
                            )
                        if switch_resp.reason != "OK":
                            await self._abort_reservation(
                                state=state,
                                shopper_id=shopper_id,
                                customer_no=customer_no,
                                reservation_no=reservation_no,
                                detail=f"Alternative timeslot switch returned {switch_resp.reason}; aborting reservation.",
                            )
                            await self._persist_progress(state)
                            return

                    else:
                        await self._abort_reservation(
                            state=state,
                            shopper_id=shopper_id,
                            customer_no=customer_no,
                            reservation_no=reservation_no,
                            detail="Shopper chose to abandon basket after ALTERNATIVE_TIMESLOTS conflict.",
                        )
                        await self._persist_progress(state)
                        return

                elif resp.reason != "OK":
                    await self._abort_reservation(
                        state=state,
                        shopper_id=shopper_id,
                        customer_no=customer_no,
                        reservation_no=reservation_no,
                        detail=f"Planning error {resp.reason}: {resp.errorInformation or 'aborting'}",
                    )
                    await self._persist_progress(state)
                    return

            # Checkout confirmation (OMS REST/JSON)
            await self._think_delay(state.mode)
            confirm_resp = await self._oms_client.customer_order_planning_confirm(
                reservation_no=reservation_no,
                customer_no=customer_no,
            )

            if confirm_resp.reason == "OK":
                async with self._state_lock:
                    state.completed_orders += 1
                    state.append_event(
                        shopper_id=shopper_id,
                        customer_no=customer_no,
                        reservation_no=reservation_no,
                        action="ORDER_CONFIRMED",
                        reason=confirm_resp.reason,
                        detail=f"Confirmed order {confirm_resp.customerOrderNo or reservation_no} ({len(current_lines)} {business_profile.name} lines).",
                    )
            else:
                async with self._state_lock:
                    state.failed_orders += 1
                    state.append_event(
                        shopper_id=shopper_id,
                        customer_no=customer_no,
                        reservation_no=reservation_no,
                        action="CONFIRM_FAILED",
                        reason=confirm_resp.reason,
                        detail=confirm_resp.errorInformation or "Checkout confirmation rejected.",
                    )

        except OMSClientError as exc:
            if exc.disposition == "abort":
                if reservation_no:
                    await self._abort_reservation(
                        state=state,
                        shopper_id=shopper_id,
                        customer_no=customer_no,
                        reservation_no=reservation_no,
                        detail=f"HTTP 400 abort intervention: {exc.message[:180]}",
                    )
                else:
                    async with self._state_lock:
                        state.aborted_orders += 1
                        state.append_event(
                            shopper_id=shopper_id,
                            customer_no=customer_no,
                            reservation_no=None,
                            action="ABORT_INTERVENTION",
                            reason="HTTP_400",
                            detail=exc.message[:180],
                        )
            else:
                if reservation_no:
                    try:
                        await self._oms_client.reservation_abort(reservation_no=reservation_no)
                    except Exception:
                        pass
                async with self._state_lock:
                    state.failed_orders += 1
                    state.append_event(
                        shopper_id=shopper_id,
                        customer_no=customer_no,
                        reservation_no=reservation_no,
                        action="OMS_HTTP_ABANDONED",
                        reason=f"HTTP_{exc.status_code}",
                        detail=exc.message[:180],
                    )
        except Exception as exc:
            async with self._state_lock:
                state.failed_orders += 1
                state.append_event(
                    shopper_id=shopper_id,
                    customer_no=customer_no,
                    reservation_no=reservation_no,
                    action="SHOPPER_EXCEPTION",
                    reason="UNEXPECTED_ERROR",
                    detail=str(exc)[:180],
                )

        await self._persist_progress(state)

    def start_scheduler(self) -> None:
        if not self._settings.SCHEDULER_ENABLED or self._scheduler_task is not None:
            return
        self._scheduler_task = asyncio.create_task(self._scheduler_loop())

    async def stop_scheduler(self) -> None:
        if self._scheduler_task:
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass
            self._scheduler_task = None

    async def _scheduler_loop(self) -> None:
        while True:
            await asyncio.sleep(self._settings.SCHEDULER_INTERVAL_SECONDS)
            try:
                await self._db_client.sync_profiles()
                profile = await self._db_client.get_area_profile(self._settings.SCHEDULER_AREA_PROFILE_ID)
                if profile is None:
                    continue
                business_profile = await self._db_client.get_business_profile(
                    code=self._settings.SCHEDULER_BUSINESS_PROFILE_CODE
                )
                clamped_concurrency = min(
                    profile.max_concurrency,
                    max(profile.min_concurrency, self._settings.SCHEDULER_CONCURRENCY),
                )
                target_orders = profile.default_order_count
                if profile.max_orders is not None:
                    if profile.max_orders == 0 or target_orders == 0:
                        continue
                    target_orders = min(target_orders, profile.max_orders)
                if target_orders < 1:
                    continue

                await self.start_simulation(
                    area_profile_id=profile.id,
                    business_profile_id=business_profile.id if business_profile else None,
                    target_orders=target_orders,
                    existing_customer_ratio=float(profile.existing_customer_ratio),
                    concurrency=clamped_concurrency,
                    mode=profile.default_mode,
                    triggered_by="scheduler",
                    created_by="n/a",
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                continue
