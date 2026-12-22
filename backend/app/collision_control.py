"""
Unified Concurrency Control Layer for Hybrid Collision Handling.

Implements the canonical two-tier locking architecture without requiring a heavy
message broker:

  - Tier 1 (InMemoryCollisionProvider): Zero-dependency local coordination for
    single-instance deployments using a ref-counted keyed mutex registry and an
    ephemeral TTL lock/response store.
  - Tier 2 (RedisCollisionProvider): Distributed coordination for Redis, Valkey,
    or Dragonfly using atomic SET NX PX, safe Lua compare-and-delete release,
    and Pub/Sub unlock wakeups (subscribe before acquire to avoid races).

Provider selection auto-detects REDIS_URL at startup and enforces a strict
split-brain guard: when DEPLOYMENT_REPLICAS > 1 or COLLISION_REQUIRE_REDIS=true,
startup fails fast instead of silently falling back to in-memory locking.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Awaitable, Callable, TypeVar
from urllib.parse import urlsplit

logger = logging.getLogger("phedron.collision")

T = TypeVar("T")

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_SAFE_RESOURCE_ID_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,128}$")

# Atomic compare-and-delete release script so a slow worker never deletes a lock
# that expired and was subsequently re-acquired by another request.
_REDIS_SAFE_RELEASE_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else
    return 0
end
"""


class CollisionPolicy(IntEnum):
    """Mirrors proto enum phedron.db.v1.CollisionPolicy."""

    UNSPECIFIED = 0
    QUEUE = 1
    SINGLE_WINNER = 2

    @property
    def wire_name(self) -> str:
        if self is CollisionPolicy.SINGLE_WINNER:
            return "single_winner"
        if self is CollisionPolicy.QUEUE:
            return "queue"
        return "unspecified"


def normalize_collision_policy(
    raw: CollisionPolicy | str | int | None,
    *,
    default: CollisionPolicy | str = CollisionPolicy.QUEUE,
) -> CollisionPolicy:
    """Resolve an incoming collision policy (int, enum, or string) to a concrete policy."""
    fallback = _coerce_concrete_policy(default)
    if raw is None:
        return fallback
    if isinstance(raw, CollisionPolicy):
        return fallback if raw is CollisionPolicy.UNSPECIFIED else raw
    if isinstance(raw, int) and not isinstance(raw, bool):
        if raw == int(CollisionPolicy.SINGLE_WINNER):
            return CollisionPolicy.SINGLE_WINNER
        if raw == int(CollisionPolicy.QUEUE):
            return CollisionPolicy.QUEUE
        if raw == int(CollisionPolicy.UNSPECIFIED):
            return fallback
        raise ValueError(f"Unsupported CollisionPolicy integer value: {raw}")
    if isinstance(raw, str):
        cleaned = raw.strip().lower().replace("-", "_")
        if not cleaned or cleaned in ("unspecified", "collision_policy_unspecified"):
            return fallback
        if cleaned in ("queue", "collision_policy_queue"):
            return CollisionPolicy.QUEUE
        if cleaned in ("single_winner", "singlewinner", "collision_policy_single_winner"):
            return CollisionPolicy.SINGLE_WINNER
        raise ValueError(
            f"Unsupported collision_policy '{raw}'. Expected 'queue' or 'single_winner'."
        )
    raise ValueError(f"Unsupported collision_policy type: {type(raw).__name__}")


def _coerce_concrete_policy(value: CollisionPolicy | str) -> CollisionPolicy:
    if isinstance(value, CollisionPolicy):
        return CollisionPolicy.SINGLE_WINNER if value is CollisionPolicy.SINGLE_WINNER else CollisionPolicy.QUEUE
    cleaned = str(value).strip().lower().replace("-", "_")
    if cleaned in ("single_winner", "singlewinner", "collision_policy_single_winner"):
        return CollisionPolicy.SINGLE_WINNER
    return CollisionPolicy.QUEUE


def validate_idempotency_key(raw: str | None) -> str | None:
    """Validate optional client-supplied idempotency key to prevent key injection."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if not IDEMPOTENCY_KEY_RE.match(cleaned):
        raise ValueError(
            "idempotency_key must be 1..128 characters matching ^[A-Za-z0-9._:-]+$"
        )
    return cleaned


def validate_resource_id(resource_id: str) -> str:
    cleaned = (resource_id or "").strip()
    if not _SAFE_RESOURCE_ID_RE.match(cleaned):
        raise ValueError(
            f"Invalid resource_id '{resource_id}'. Expected 1..128 chars matching ^[A-Za-z0-9._:/-]+$"
        )
    return cleaned


def sanitize_redis_url_for_log(redis_url: str) -> str:
    """Return scheme://host:port/db without credentials for safe logging."""
    try:
        parsed = urlsplit(redis_url)
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        path = parsed.path or ""
        return f"{parsed.scheme}://{host}{port}{path}"
    except Exception:
        return "redis://<redacted>"


def _scope_idempotency_key(resource_id: str, owner_scope: str, idempotency_key: str) -> str:
    """
    Hash owner_scope (e.g. OIDC sub) with the client idempotency key so two
    distinct users supplying the same key string can never collide or read each
    other's cached response.
    """
    digest = hashlib.sha256(f"{owner_scope}\x00{idempotency_key}".encode("utf-8")).hexdigest()[:32]
    return f"idem:{resource_id}:{digest}"


class CollisionError(RuntimeError):
    """Base exception for concurrency-control failures."""


class CollisionConflictError(CollisionError):
    """Raised under SINGLE_WINNER when a resource lock is already held (HTTP 409 / gRPC ABORTED)."""

    def __init__(self, message: str, *, resource_id: str, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.resource_id = resource_id
        self.retry_after_seconds = retry_after_seconds


class CollisionTimeoutError(CollisionError):
    """Raised when waiting in QUEUE mode exceeds the request deadline (HTTP 504 / gRPC DEADLINE_EXCEEDED)."""

    def __init__(self, message: str, *, resource_id: str, timeout_seconds: float) -> None:
        super().__init__(message)
        self.resource_id = resource_id
        self.timeout_seconds = timeout_seconds


@dataclass(slots=True)
class CollisionOutcome:
    """Structured result returned by UnifiedCollisionController.execute."""

    value: Any
    policy: CollisionPolicy
    provider: str
    deduplicated: bool = False
    cached_payload: dict[str, Any] | None = None


@dataclass(slots=True)
class _RefCountedMutex:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    ref_count: int = 0


@dataclass(slots=True)
class _EphemeralEntry:
    status: str  # "IN_PROGRESS" | "COMPLETED"
    owner_token: str
    expires_at: float
    idempotency_scope_key: str | None = None
    cached_payload: dict[str, Any] | None = None


@dataclass(slots=True)
class _IdempotencyEntry:
    expires_at: float
    payload: dict[str, Any]


class CollisionProvider(ABC):
    """Abstract tiered locking provider."""

    name: str

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def ping(self) -> bool:
        return True

    @abstractmethod
    async def execute(
        self,
        *,
        resource_id: str,
        policy: CollisionPolicy,
        owner_scope: str,
        idempotency_key: str | None,
        lock_ttl_seconds: float,
        queue_timeout_seconds: float,
        result_ttl_seconds: float,
        idempotency_ttl_seconds: float,
        action: Callable[[], Awaitable[T]],
        serialize: Callable[[T], dict[str, Any]] | None = None,
    ) -> CollisionOutcome:
        ...


class InMemoryCollisionProvider(CollisionProvider):
    """
    Tier 1 single-node provider.

    Core structures:
      1. Keyed Mutex Registry (dict[resource_id, _RefCountedMutex]) — deleted on
         release when ref_count == 0 to avoid memory leaks.
      2. Ephemeral TTL Store (dict[resource_id, _EphemeralEntry]) — tracks active
         SINGLE_WINNER locks, mandatory safety expiration timestamps, and short-
         lived cached payloads.
      3. Idempotency TTL Store (dict[scoped_key, _IdempotencyEntry]) — deduplicates
         offline-sync retries for matching (resource_id, owner_scope, idempotency_key).
    """

    name = "in-memory"

    def __init__(self, *, max_cache_entries: int = 4096) -> None:
        self._mutexes: dict[str, _RefCountedMutex] = {}
        self._ephemeral: dict[str, _EphemeralEntry] = {}
        self._idempotency: dict[str, _IdempotencyEntry] = {}
        self._max_cache_entries = max(64, int(max_cache_entries))

    @property
    def active_mutex_count(self) -> int:
        """Exposed for tests and health diagnostics to verify zero leaks."""
        return len(self._mutexes)

    def _evict_expired(self, now: float) -> None:
        expired_locks = [k for k, v in self._ephemeral.items() if v.expires_at <= now]
        for key in expired_locks:
            self._ephemeral.pop(key, None)

        if len(self._idempotency) > self._max_cache_entries // 2:
            expired_idem = [k for k, v in self._idempotency.items() if v.expires_at <= now]
            for key in expired_idem:
                self._idempotency.pop(key, None)
            # If still above hard cap after removing expired entries, trim oldest.
            overflow = len(self._idempotency) - self._max_cache_entries
            if overflow > 0:
                oldest = sorted(self._idempotency.items(), key=lambda kv: kv[1].expires_at)[:overflow]
                for key, _ in oldest:
                    self._idempotency.pop(key, None)

    def _get_cached_idempotency(self, scope_key: str | None, now: float) -> dict[str, Any] | None:
        if not scope_key:
            return None
        entry = self._idempotency.get(scope_key)
        if entry is None:
            return None
        if entry.expires_at <= now:
            self._idempotency.pop(scope_key, None)
            return None
        return entry.payload

    def _store_idempotency(
        self, scope_key: str | None, payload: dict[str, Any], ttl_seconds: float, now: float
    ) -> None:
        if not scope_key or ttl_seconds <= 0:
            return
        self._idempotency[scope_key] = _IdempotencyEntry(
            expires_at=now + ttl_seconds,
            payload=payload,
        )

    async def execute(
        self,
        *,
        resource_id: str,
        policy: CollisionPolicy,
        owner_scope: str,
        idempotency_key: str | None,
        lock_ttl_seconds: float,
        queue_timeout_seconds: float,
        result_ttl_seconds: float,
        idempotency_ttl_seconds: float,
        action: Callable[[], Awaitable[T]],
        serialize: Callable[[T], dict[str, Any]] | None = None,
    ) -> CollisionOutcome:
        now = time.monotonic()
        self._evict_expired(now)
        scope_key = (
            _scope_idempotency_key(resource_id, owner_scope, idempotency_key)
            if idempotency_key
            else None
        )

        # Fast-path idempotency check before contending on any lock
        cached_idem = self._get_cached_idempotency(scope_key, now)
        if cached_idem is not None:
            return CollisionOutcome(
                value=None,
                policy=policy,
                provider=self.name,
                deduplicated=True,
                cached_payload=cached_idem,
            )

        if policy is CollisionPolicy.SINGLE_WINNER:
            return await self._execute_single_winner(
                resource_id=resource_id,
                scope_key=scope_key,
                lock_ttl_seconds=lock_ttl_seconds,
                result_ttl_seconds=result_ttl_seconds,
                idempotency_ttl_seconds=idempotency_ttl_seconds,
                action=action,
                serialize=serialize,
            )

        return await self._execute_queue(
            resource_id=resource_id,
            scope_key=scope_key,
            queue_timeout_seconds=queue_timeout_seconds,
            lock_ttl_seconds=lock_ttl_seconds,
            idempotency_ttl_seconds=idempotency_ttl_seconds,
            action=action,
            serialize=serialize,
        )

    async def _execute_queue(
        self,
        *,
        resource_id: str,
        scope_key: str | None,
        queue_timeout_seconds: float,
        lock_ttl_seconds: float,
        idempotency_ttl_seconds: float,
        action: Callable[[], Awaitable[T]],
        serialize: Callable[[T], dict[str, Any]] | None,
    ) -> CollisionOutcome:
        # 1. Fetch or create ref-counted mutex and increment ref_count synchronously
        entry = self._mutexes.get(resource_id)
        if entry is None:
            entry = _RefCountedMutex()
            self._mutexes[resource_id] = entry
        entry.ref_count += 1
        acquired = False

        try:
            # 2. Await acquisition bounded strictly by deadline
            try:
                await asyncio.wait_for(entry.lock.acquire(), timeout=max(0.05, queue_timeout_seconds))
                acquired = True
            except asyncio.TimeoutError as exc:
                raise CollisionTimeoutError(
                    f"Timed out waiting for resource lock on '{resource_id}' after {queue_timeout_seconds:.1f}s.",
                    resource_id=resource_id,
                    timeout_seconds=queue_timeout_seconds,
                ) from exc

            # Re-check idempotency after acquiring lock (handles concurrent identical retries)
            now = time.monotonic()
            cached_idem = self._get_cached_idempotency(scope_key, now)
            if cached_idem is not None:
                return CollisionOutcome(
                    value=None,
                    policy=CollisionPolicy.QUEUE,
                    provider=self.name,
                    deduplicated=True,
                    cached_payload=cached_idem,
                )

            # 3. Execute business logic under mandatory safety TTL bound
            try:
                result = await asyncio.wait_for(action(), timeout=max(0.1, lock_ttl_seconds))
            except asyncio.TimeoutError as exc:
                raise CollisionTimeoutError(
                    f"Critical section for '{resource_id}' exceeded safety lock TTL ({lock_ttl_seconds:.1f}s).",
                    resource_id=resource_id,
                    timeout_seconds=lock_ttl_seconds,
                ) from exc

            serialized = serialize(result) if serialize is not None else None
            if serialized is not None:
                self._store_idempotency(scope_key, serialized, idempotency_ttl_seconds, time.monotonic())

            return CollisionOutcome(
                value=result,
                policy=CollisionPolicy.QUEUE,
                provider=self.name,
                deduplicated=False,
                cached_payload=serialized,
            )
        finally:
            # 4. Always release mutex, decrement ref_count, and remove if zero (no leak)
            if acquired and entry.lock.locked():
                entry.lock.release()
            entry.ref_count -= 1
            if entry.ref_count <= 0 and not entry.lock.locked():
                current = self._mutexes.get(resource_id)
                if current is entry:
                    self._mutexes.pop(resource_id, None)

    async def _execute_single_winner(
        self,
        *,
        resource_id: str,
        scope_key: str | None,
        lock_ttl_seconds: float,
        result_ttl_seconds: float,
        idempotency_ttl_seconds: float,
        action: Callable[[], Awaitable[T]],
        serialize: Callable[[T], dict[str, Any]] | None,
    ) -> CollisionOutcome:
        # 1. Synchronous check-and-set on the Ephemeral TTL Store (no await inside CAS)
        now = time.monotonic()
        existing = self._ephemeral.get(resource_id)
        if existing is not None and existing.expires_at > now:
            # Return cached response if same caller retried with the exact same idempotency_key
            if (
                existing.status == "COMPLETED"
                and scope_key is not None
                and existing.idempotency_scope_key == scope_key
                and existing.cached_payload is not None
            ):
                return CollisionOutcome(
                    value=None,
                    policy=CollisionPolicy.SINGLE_WINNER,
                    provider=self.name,
                    deduplicated=True,
                    cached_payload=existing.cached_payload,
                )
            retry_after = max(0.5, existing.expires_at - now)
            raise CollisionConflictError(
                f"Concurrent action already in progress for '{resource_id}' (SINGLE_WINNER).",
                resource_id=resource_id,
                retry_after_seconds=retry_after,
            )

        owner_token = uuid.uuid4().hex
        self._ephemeral[resource_id] = _EphemeralEntry(
            status="IN_PROGRESS",
            owner_token=owner_token,
            expires_at=now + max(0.1, lock_ttl_seconds),
            idempotency_scope_key=scope_key,
        )

        # 2. Execute business logic; on success transition to short-lived COMPLETED cache
        succeeded = False
        try:
            try:
                result = await asyncio.wait_for(action(), timeout=max(0.1, lock_ttl_seconds))
            except asyncio.TimeoutError as exc:
                raise CollisionTimeoutError(
                    f"SINGLE_WINNER action for '{resource_id}' exceeded lock TTL ({lock_ttl_seconds:.1f}s).",
                    resource_id=resource_id,
                    timeout_seconds=lock_ttl_seconds,
                ) from exc

            serialized = serialize(result) if serialize is not None else None
            done_now = time.monotonic()
            if serialized is not None:
                self._store_idempotency(scope_key, serialized, idempotency_ttl_seconds, done_now)
            current = self._ephemeral.get(resource_id)
            if current is not None and current.owner_token == owner_token:
                if serialized is not None and result_ttl_seconds > 0:
                    current.status = "COMPLETED"
                    current.expires_at = done_now + result_ttl_seconds
                    current.cached_payload = serialized
                else:
                    self._ephemeral.pop(resource_id, None)
            succeeded = True
            return CollisionOutcome(
                value=result,
                policy=CollisionPolicy.SINGLE_WINNER,
                provider=self.name,
                deduplicated=False,
                cached_payload=serialized,
            )
        finally:
            if not succeeded:
                current = self._ephemeral.get(resource_id)
                if current is not None and current.owner_token == owner_token:
                    self._ephemeral.pop(resource_id, None)


class RedisCollisionProvider(CollisionProvider):
    """
    Tier 2 Redis/Valkey/Dragonfly distributed provider.

    Uses:
      - Atomic `SET lock:{resource_id} {owner_token} NX PX {ttl_ms}`
      - Safe release via Lua script (`GET == token -> DEL`)
      - Event-driven wakeup via Pub/Sub channel `unlock:{resource_id}`
        (subscribes BEFORE attempting lock acquisition to prevent lost wakeups)
      - Idempotency cache `idem:{resource_id}:{hashed_key}` with TTL
      - Short-lived result cache `result:{resource_id}` for SINGLE_WINNER
    """

    name = "redis"

    def __init__(
        self,
        redis_url: str,
        *,
        client_factory: Callable[[str], Any] | None = None,
        key_prefix: str = "phedron:collision:",
    ) -> None:
        self._redis_url = redis_url
        self._client_factory = client_factory
        self._key_prefix = key_prefix
        self._client: Any = None

    def _lock_key(self, resource_id: str) -> str:
        return f"{self._key_prefix}lock:{resource_id}"

    def _unlock_channel(self, resource_id: str) -> str:
        return f"{self._key_prefix}unlock:{resource_id}"

    def _result_key(self, resource_id: str) -> str:
        return f"{self._key_prefix}result:{resource_id}"

    def _idem_key(self, scope_key: str) -> str:
        return f"{self._key_prefix}{scope_key}"

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        if self._client_factory is not None:
            self._client = self._client_factory(self._redis_url)
            return self._client
        try:
            import redis.asyncio as aioredis  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "REDIS_URL is configured but the 'redis' Python package is not installed. "
                "Install redis>=5.2.0 or unset REDIS_URL for single-node in-memory mode."
            ) from exc
        self._client = aioredis.from_url(
            self._redis_url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=3.0,
            socket_timeout=5.0,
            health_check_interval=30,
        )
        return self._client

    async def start(self) -> None:
        client = self._ensure_client()
        ok = await client.ping()
        if not ok:
            raise RuntimeError(
                f"Redis health check failed for {sanitize_redis_url_for_log(self._redis_url)}"
            )

    async def ping(self) -> bool:
        try:
            client = self._ensure_client()
            return bool(await client.ping())
        except Exception:
            return False

    async def close(self) -> None:
        if self._client is not None:
            close_fn = getattr(self._client, "aclose", None) or getattr(self._client, "close", None)
            if close_fn is not None:
                res = close_fn()
                if asyncio.iscoroutine(res):
                    await res
            self._client = None

    async def _safe_release(self, client: Any, lock_key: str, owner_token: str, unlock_channel: str | None) -> None:
        try:
            released = await client.eval(_REDIS_SAFE_RELEASE_LUA, 1, lock_key, owner_token)
            if released and unlock_channel:
                await client.publish(unlock_channel, "1")
        except Exception as exc:
            logger.warning(
                "Failed releasing distributed lock key=%s: %s",
                lock_key,
                type(exc).__name__,
            )

    async def _read_json(self, client: Any, key: str) -> dict[str, Any] | None:
        raw = await client.get(key)
        if not raw:
            return None
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except (TypeError, json.JSONDecodeError):
            return None

    async def execute(
        self,
        *,
        resource_id: str,
        policy: CollisionPolicy,
        owner_scope: str,
        idempotency_key: str | None,
        lock_ttl_seconds: float,
        queue_timeout_seconds: float,
        result_ttl_seconds: float,
        idempotency_ttl_seconds: float,
        action: Callable[[], Awaitable[T]],
        serialize: Callable[[T], dict[str, Any]] | None = None,
    ) -> CollisionOutcome:
        client = self._ensure_client()
        scope_key = (
            _scope_idempotency_key(resource_id, owner_scope, idempotency_key)
            if idempotency_key
            else None
        )

        # Check idempotency cache first
        if scope_key is not None:
            cached = await self._read_json(client, self._idem_key(scope_key))
            if cached is not None:
                return CollisionOutcome(
                    value=None,
                    policy=policy,
                    provider=self.name,
                    deduplicated=True,
                    cached_payload=cached,
                )

        if policy is CollisionPolicy.SINGLE_WINNER:
            return await self._execute_single_winner(
                client=client,
                resource_id=resource_id,
                scope_key=scope_key,
                lock_ttl_seconds=lock_ttl_seconds,
                result_ttl_seconds=result_ttl_seconds,
                idempotency_ttl_seconds=idempotency_ttl_seconds,
                action=action,
                serialize=serialize,
            )

        return await self._execute_queue(
            client=client,
            resource_id=resource_id,
            scope_key=scope_key,
            lock_ttl_seconds=lock_ttl_seconds,
            queue_timeout_seconds=queue_timeout_seconds,
            idempotency_ttl_seconds=idempotency_ttl_seconds,
            action=action,
            serialize=serialize,
        )

    async def _execute_queue(
        self,
        *,
        client: Any,
        resource_id: str,
        scope_key: str | None,
        lock_ttl_seconds: float,
        queue_timeout_seconds: float,
        idempotency_ttl_seconds: float,
        action: Callable[[], Awaitable[T]],
        serialize: Callable[[T], dict[str, Any]] | None,
    ) -> CollisionOutcome:
        lock_key = self._lock_key(resource_id)
        unlock_channel = self._unlock_channel(resource_id)
        ttl_ms = max(250, int(round(lock_ttl_seconds * 1000)))
        owner_token = uuid.uuid4().hex
        deadline = time.monotonic() + max(0.05, queue_timeout_seconds)

        # Subscribe BEFORE lock acquisition to prevent lost wakeup signals
        pubsub = client.pubsub()
        await pubsub.subscribe(unlock_channel)
        acquired = False

        try:
            while True:
                ok = await client.set(lock_key, owner_token, nx=True, px=ttl_ms)
                if ok:
                    acquired = True
                    break

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CollisionTimeoutError(
                        f"Timed out waiting for distributed lock on '{resource_id}' after {queue_timeout_seconds:.1f}s.",
                        resource_id=resource_id,
                        timeout_seconds=queue_timeout_seconds,
                    )

                wait_slice = min(remaining, 0.25)
                try:
                    await pubsub.get_message(ignore_subscribe_messages=True, timeout=wait_slice)
                except asyncio.TimeoutError:
                    pass

            # Re-check idempotency inside lock
            if scope_key is not None:
                cached = await self._read_json(client, self._idem_key(scope_key))
                if cached is not None:
                    return CollisionOutcome(
                        value=None,
                        policy=CollisionPolicy.QUEUE,
                        provider=self.name,
                        deduplicated=True,
                        cached_payload=cached,
                    )

            try:
                result = await asyncio.wait_for(action(), timeout=max(0.1, lock_ttl_seconds))
            except asyncio.TimeoutError as exc:
                raise CollisionTimeoutError(
                    f"Critical section for '{resource_id}' exceeded safety lock TTL ({lock_ttl_seconds:.1f}s).",
                    resource_id=resource_id,
                    timeout_seconds=lock_ttl_seconds,
                ) from exc

            serialized = serialize(result) if serialize is not None else None
            if serialized is not None and scope_key is not None and idempotency_ttl_seconds > 0:
                await client.set(
                    self._idem_key(scope_key),
                    json.dumps(serialized),
                    ex=max(1, int(round(idempotency_ttl_seconds))),
                )

            return CollisionOutcome(
                value=result,
                policy=CollisionPolicy.QUEUE,
                provider=self.name,
                deduplicated=False,
                cached_payload=serialized,
            )
        finally:
            try:
                await pubsub.unsubscribe(unlock_channel)
            except Exception:
                pass
            try:
                close_pubsub = getattr(pubsub, "aclose", None) or getattr(pubsub, "close", None)
                if close_pubsub is not None:
                    res = close_pubsub()
                    if asyncio.iscoroutine(res):
                        await res
            except Exception:
                pass
            if acquired:
                await self._safe_release(client, lock_key, owner_token, unlock_channel)

    async def _execute_single_winner(
        self,
        *,
        client: Any,
        resource_id: str,
        scope_key: str | None,
        lock_ttl_seconds: float,
        result_ttl_seconds: float,
        idempotency_ttl_seconds: float,
        action: Callable[[], Awaitable[T]],
        serialize: Callable[[T], dict[str, Any]] | None,
    ) -> CollisionOutcome:
        lock_key = self._lock_key(resource_id)
        unlock_channel = self._unlock_channel(resource_id)
        ttl_ms = max(250, int(round(lock_ttl_seconds * 1000)))
        owner_token = uuid.uuid4().hex

        acquired = await client.set(lock_key, owner_token, nx=True, px=ttl_ms)
        if not acquired:
            raise CollisionConflictError(
                f"Concurrent action already in progress for '{resource_id}' (SINGLE_WINNER).",
                resource_id=resource_id,
                retry_after_seconds=min(5.0, max(1.0, lock_ttl_seconds / 4.0)),
            )

        try:
            try:
                result = await asyncio.wait_for(action(), timeout=max(0.1, lock_ttl_seconds))
            except asyncio.TimeoutError as exc:
                raise CollisionTimeoutError(
                    f"SINGLE_WINNER action for '{resource_id}' exceeded lock TTL ({lock_ttl_seconds:.1f}s).",
                    resource_id=resource_id,
                    timeout_seconds=lock_ttl_seconds,
                ) from exc

            serialized = serialize(result) if serialize is not None else None
            if serialized is not None:
                payload_json = json.dumps(serialized)
                if result_ttl_seconds > 0:
                    await client.set(
                        self._result_key(resource_id),
                        payload_json,
                        ex=max(1, int(round(result_ttl_seconds))),
                    )
                if scope_key is not None and idempotency_ttl_seconds > 0:
                    await client.set(
                        self._idem_key(scope_key),
                        payload_json,
                        ex=max(1, int(round(idempotency_ttl_seconds))),
                    )

            return CollisionOutcome(
                value=result,
                policy=CollisionPolicy.SINGLE_WINNER,
                provider=self.name,
                deduplicated=False,
                cached_payload=serialized,
            )
        finally:
            await self._safe_release(client, lock_key, owner_token, unlock_channel)


class UnifiedCollisionController:
    """
    Facade managing tiered provider selection, startup split-brain protection,
    and per-request policy/deadline/idempotency enforcement.
    """

    def __init__(
        self,
        *,
        redis_url: str = "",
        require_redis: bool = False,
        deployment_replicas: int = 1,
        default_policy: CollisionPolicy | str = CollisionPolicy.QUEUE,
        lock_ttl_seconds: float = 30.0,
        queue_deadline_seconds: float = 10.0,
        result_ttl_seconds: float = 5.0,
        idempotency_ttl_seconds: float = 300.0,
        redis_client_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._redis_url = (redis_url or "").strip()
        self._require_redis = bool(require_redis or deployment_replicas > 1)
        self._deployment_replicas = max(1, int(deployment_replicas))
        self._default_policy = _coerce_concrete_policy(default_policy)
        self._lock_ttl_seconds = max(1.0, float(lock_ttl_seconds))
        self._queue_deadline_seconds = max(0.5, float(queue_deadline_seconds))
        self._result_ttl_seconds = max(0.0, float(result_ttl_seconds))
        self._idempotency_ttl_seconds = max(0.0, float(idempotency_ttl_seconds))
        self._redis_client_factory = redis_client_factory
        self._provider: CollisionProvider = InMemoryCollisionProvider()
        self._started = False

    @classmethod
    def from_settings(cls, settings: Any) -> "UnifiedCollisionController":
        return cls(
            redis_url=getattr(settings, "REDIS_URL", ""),
            require_redis=bool(getattr(settings, "COLLISION_REQUIRE_REDIS", False)),
            deployment_replicas=int(getattr(settings, "DEPLOYMENT_REPLICAS", 1)),
            default_policy=getattr(settings, "COLLISION_DEFAULT_POLICY", "queue"),
            lock_ttl_seconds=float(getattr(settings, "COLLISION_LOCK_TTL_SECONDS", 30.0)),
            queue_deadline_seconds=float(getattr(settings, "COLLISION_QUEUE_DEADLINE_SECONDS", 10.0)),
            result_ttl_seconds=float(getattr(settings, "COLLISION_RESULT_TTL_SECONDS", 5.0)),
            idempotency_ttl_seconds=float(getattr(settings, "COLLISION_IDEMPOTENCY_TTL_SECONDS", 300.0)),
        )

    @property
    def provider_name(self) -> str:
        return self._provider.name

    @property
    def default_policy(self) -> CollisionPolicy:
        return self._default_policy

    @property
    def provider(self) -> CollisionProvider:
        return self._provider

    async def start(self) -> None:
        if self._started:
            return
        if self._redis_url:
            redis_provider = RedisCollisionProvider(
                self._redis_url,
                client_factory=self._redis_client_factory,
            )
            try:
                await redis_provider.start()
            except Exception as exc:
                await redis_provider.close()
                safe_url = sanitize_redis_url_for_log(self._redis_url)
                if self._require_redis:
                    raise RuntimeError(
                        f"Split-brain guard: Redis ({safe_url}) is unreachable and "
                        f"multi-replica/required-Redis mode is active "
                        f"(DEPLOYMENT_REPLICAS={self._deployment_replicas}, "
                        f"COLLISION_REQUIRE_REDIS={self._require_redis})."
                    ) from exc
                logger.warning(
                    "Redis collision provider (%s) unreachable (%s); falling back to single-node in-memory locking.",
                    safe_url,
                    type(exc).__name__,
                )
                self._provider = InMemoryCollisionProvider()
            else:
                self._provider = redis_provider
                logger.info(
                    "Collision control initialized with distributed Redis provider (%s).",
                    sanitize_redis_url_for_log(self._redis_url),
                )
        else:
            if self._require_redis:
                raise RuntimeError(
                    "Split-brain guard: REDIS_URL must be configured when "
                    f"DEPLOYMENT_REPLICAS={self._deployment_replicas} (> 1) or "
                    "COLLISION_REQUIRE_REDIS=true. Refusing to fall back to in-memory locks."
                )
            self._provider = InMemoryCollisionProvider()
            logger.info(
                "Collision control initialized with single-node in-memory provider."
            )
        self._started = True

    async def close(self) -> None:
        await self._provider.close()
        self._started = False

    async def ping(self) -> bool:
        return await self._provider.ping()

    async def execute(
        self,
        *,
        resource_id: str,
        action: Callable[[], Awaitable[T]],
        policy: CollisionPolicy | str | int | None = None,
        owner_scope: str = "n/a",
        idempotency_key: str | None = None,
        lock_timeout_seconds: float | None = None,
        serialize: Callable[[T], dict[str, Any]] | None = None,
    ) -> CollisionOutcome:
        safe_resource_id = validate_resource_id(resource_id)
        effective_policy = normalize_collision_policy(policy, default=self._default_policy)
        safe_idem_key = validate_idempotency_key(idempotency_key)
        effective_queue_timeout = (
            min(120.0, max(0.5, float(lock_timeout_seconds)))
            if lock_timeout_seconds is not None
            else self._queue_deadline_seconds
        )
        return await self._provider.execute(
            resource_id=safe_resource_id,
            policy=effective_policy,
            owner_scope=(owner_scope or "n/a").strip()[:128] or "n/a",
            idempotency_key=safe_idem_key,
            lock_ttl_seconds=self._lock_ttl_seconds,
            queue_timeout_seconds=effective_queue_timeout,
            result_ttl_seconds=self._result_ttl_seconds,
            idempotency_ttl_seconds=self._idempotency_ttl_seconds,
            action=action,
            serialize=serialize,
        )
