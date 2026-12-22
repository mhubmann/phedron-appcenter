import asyncio
import pytest

from app.collision_control import (
    CollisionConflictError,
    CollisionPolicy,
    CollisionTimeoutError,
    InMemoryCollisionProvider,
    RedisCollisionProvider,
    UnifiedCollisionController,
    _REDIS_SAFE_RELEASE_LUA,
    normalize_collision_policy,
    sanitize_redis_url_for_log,
    validate_idempotency_key,
    validate_resource_id,
)


class _FakePubSub:
    def __init__(self, events: list[tuple]) -> None:
        self.events = events
        self.channels: set[str] = set()

    async def subscribe(self, channel: str) -> None:
        self.events.append(("subscribe", channel))
        self.channels.add(channel)

    async def get_message(self, ignore_subscribe_messages: bool = True, timeout: float = 0.1):
        await asyncio.sleep(min(timeout, 0.02))
        return None

    async def unsubscribe(self, channel: str) -> None:
        self.events.append(("unsubscribe", channel))
        self.channels.discard(channel)

    async def aclose(self) -> None:
        return None


class _FakeRedis:
    def __init__(self, *, reachable: bool = True) -> None:
        self.reachable = reachable
        self.kv: dict[str, str] = {}
        self.events: list[tuple] = []
        self.published: list[tuple[str, str]] = []

    async def ping(self) -> bool:
        if not self.reachable:
            raise ConnectionError("redis unreachable")
        return True

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def set(self, key: str, value: str, nx: bool = False, px: int | None = None, ex: int | None = None) -> bool:
        self.events.append(("set", key, nx, px, ex))
        if nx and key in self.kv:
            return False
        self.kv[key] = value
        return True

    async def eval(self, script: str, numkeys: int, key: str, token: str) -> int:
        self.events.append(("eval_release", key))
        if self.kv.get(key) == token:
            del self.kv[key]
            return 1
        return 0

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, message))
        return 1

    def pubsub(self) -> _FakePubSub:
        return _FakePubSub(self.events)

    async def aclose(self) -> None:
        return None


def test_normalize_collision_policy_variants() -> None:
    assert normalize_collision_policy(None) is CollisionPolicy.QUEUE
    assert normalize_collision_policy(CollisionPolicy.UNSPECIFIED) is CollisionPolicy.QUEUE
    assert normalize_collision_policy(CollisionPolicy.UNSPECIFIED, default="single_winner") is CollisionPolicy.SINGLE_WINNER
    assert normalize_collision_policy("single-winner") is CollisionPolicy.SINGLE_WINNER
    assert normalize_collision_policy(2) is CollisionPolicy.SINGLE_WINNER
    with pytest.raises(ValueError):
        normalize_collision_policy("invalid_mode")


def test_validation_and_credential_scrubbing() -> None:
    assert sanitize_redis_url_for_log("rediss://user:secret@redis.internal:6380/0") == "rediss://redis.internal:6380/0"
    assert validate_idempotency_key("req-123_abc:45.6") == "req-123_abc:45.6"
    assert validate_idempotency_key("   ") is None
    assert validate_resource_id("region:42") == "region:42"

    for bad_key in ("../bad", "has space", "line\nbreak", "wild*card"):
        with pytest.raises(ValueError):
            validate_idempotency_key(bad_key)

    with pytest.raises(ValueError):
        validate_resource_id("region:{bad}")


def test_in_memory_queue_serializes_and_cleans_up_mutexes() -> None:
    async def scenario() -> None:
        provider = InMemoryCollisionProvider()
        order: list[str] = []

        async def worker(idx: int):
            async def act():
                order.append(f"start-{idx}")
                await asyncio.sleep(0.02)
                order.append(f"end-{idx}")
                return {"run_id": f"r-{idx}"}

            return await provider.execute(
                resource_id="region:1",
                policy=CollisionPolicy.QUEUE,
                owner_scope="user-a",
                idempotency_key=None,
                lock_ttl_seconds=5.0,
                queue_timeout_seconds=2.0,
                result_ttl_seconds=2.0,
                idempotency_ttl_seconds=60.0,
                action=act,
                serialize=lambda v: v,
            )

        await asyncio.gather(worker(1), worker(2))
        assert order in (
            ["start-1", "end-1", "start-2", "end-2"],
            ["start-2", "end-2", "start-1", "end-1"],
        )
        assert provider.active_mutex_count == 0

    asyncio.run(scenario())


def test_in_memory_queue_deadline_timeout() -> None:
    async def scenario() -> None:
        provider = InMemoryCollisionProvider()
        gate = asyncio.Event()

        async def hold():
            async def act():
                await gate.wait()
                return {"ok": True}

            return await provider.execute(
                resource_id="region:2",
                policy=CollisionPolicy.QUEUE,
                owner_scope="user-a",
                idempotency_key=None,
                lock_ttl_seconds=2.0,
                queue_timeout_seconds=1.0,
                result_ttl_seconds=1.0,
                idempotency_ttl_seconds=10.0,
                action=act,
            )

        task = asyncio.create_task(hold())
        await asyncio.sleep(0.02)
        with pytest.raises(CollisionTimeoutError):
            await provider.execute(
                resource_id="region:2",
                policy=CollisionPolicy.QUEUE,
                owner_scope="user-b",
                idempotency_key=None,
                lock_ttl_seconds=2.0,
                queue_timeout_seconds=0.06,
                result_ttl_seconds=1.0,
                idempotency_ttl_seconds=10.0,
                action=lambda: asyncio.sleep(0),
            )
        gate.set()
        await task
        assert provider.active_mutex_count == 0

    asyncio.run(scenario())


def test_in_memory_single_winner_conflict_and_owner_scoped_idempotency() -> None:
    async def scenario() -> None:
        provider = InMemoryCollisionProvider()
        gate = asyncio.Event()

        async def act():
            await gate.wait()
            return {"run_id": "win-1"}

        first = asyncio.create_task(
            provider.execute(
                resource_id="region:3",
                policy=CollisionPolicy.SINGLE_WINNER,
                owner_scope="user-a",
                idempotency_key="idem-1",
                lock_ttl_seconds=2.0,
                queue_timeout_seconds=1.0,
                result_ttl_seconds=2.0,
                idempotency_ttl_seconds=60.0,
                action=act,
                serialize=lambda v: v,
            )
        )
        await asyncio.sleep(0.02)
        with pytest.raises(CollisionConflictError):
            await provider.execute(
                resource_id="region:3",
                policy=CollisionPolicy.SINGLE_WINNER,
                owner_scope="user-b",
                idempotency_key="idem-2",
                lock_ttl_seconds=2.0,
                queue_timeout_seconds=1.0,
                result_ttl_seconds=2.0,
                idempotency_ttl_seconds=60.0,
                action=lambda: asyncio.sleep(0),
            )

        gate.set()
        win = await first
        assert not win.deduplicated
        assert win.cached_payload == {"run_id": "win-1"}

        # Same owner + same key deduplicates cleanly
        replay = await provider.execute(
            resource_id="region:3",
            policy=CollisionPolicy.SINGLE_WINNER,
            owner_scope="user-a",
            idempotency_key="idem-1",
            lock_ttl_seconds=2.0,
            queue_timeout_seconds=1.0,
            result_ttl_seconds=2.0,
            idempotency_ttl_seconds=60.0,
            action=lambda: asyncio.sleep(0, result={"run_id": "should-not-run"}),
        )
        assert replay.deduplicated
        assert replay.cached_payload == {"run_id": "win-1"}

        # Different owner reusing the exact same key string must NOT leak user-a's response
        with pytest.raises(CollisionConflictError):
            await provider.execute(
                resource_id="region:3",
                policy=CollisionPolicy.SINGLE_WINNER,
                owner_scope="user-b",
                idempotency_key="idem-1",
                lock_ttl_seconds=2.0,
                queue_timeout_seconds=1.0,
                result_ttl_seconds=2.0,
                idempotency_ttl_seconds=60.0,
                action=lambda: asyncio.sleep(0),
            )

    asyncio.run(scenario())


def test_redis_provider_subscribe_before_acquire_and_safe_release() -> None:
    async def scenario() -> None:
        fake_redis = _FakeRedis()
        provider = RedisCollisionProvider(
            "redis://localhost:6379/0",
            client_factory=lambda _: fake_redis,
        )
        await provider.start()

        outcome = await provider.execute(
            resource_id="region:9",
            policy=CollisionPolicy.QUEUE,
            owner_scope="sub-1",
            idempotency_key="k-redis",
            lock_ttl_seconds=5.0,
            queue_timeout_seconds=1.0,
            result_ttl_seconds=5.0,
            idempotency_ttl_seconds=60.0,
            action=lambda: asyncio.sleep(0, result={"run_id": "r-redis"}),
            serialize=lambda v: v,
        )
        assert outcome.provider == "redis"
        assert outcome.value == {"run_id": "r-redis"}

        sub_idx = next(i for i, e in enumerate(fake_redis.events) if e[0] == "subscribe")
        set_idx = next(i for i, e in enumerate(fake_redis.events) if e[0] == "set" and e[2] is True)
        rel_idx = next(i for i, e in enumerate(fake_redis.events) if e[0] == "eval_release")
        assert sub_idx < set_idx < rel_idx
        assert fake_redis.published == [("phedron:collision:unlock:region:9", "1")]

        # Stale token must never delete a newly acquired foreign lock
        fake_redis.kv["phedron:collision:lock:region:9"] = "new-owner-token"
        deleted = await fake_redis.eval(
            _REDIS_SAFE_RELEASE_LUA, 1, "phedron:collision:lock:region:9", "stale-token"
        )
        assert deleted == 0
        assert fake_redis.kv["phedron:collision:lock:region:9"] == "new-owner-token"

        # Matching idempotency retry returns cached result
        replay = await provider.execute(
            resource_id="region:9",
            policy=CollisionPolicy.SINGLE_WINNER,
            owner_scope="sub-1",
            idempotency_key="k-redis",
            lock_ttl_seconds=5.0,
            queue_timeout_seconds=1.0,
            result_ttl_seconds=5.0,
            idempotency_ttl_seconds=60.0,
            action=lambda: asyncio.sleep(0, result={"run_id": "should-not-run"}),
        )
        assert replay.deduplicated
        assert replay.cached_payload == {"run_id": "r-redis"}

    asyncio.run(scenario())


def test_unified_controller_split_brain_guards() -> None:
    async def scenario() -> None:
        single = UnifiedCollisionController(redis_url="", deployment_replicas=1, require_redis=False)
        await single.start()
        assert single.provider_name == "in-memory"

        multi = UnifiedCollisionController(redis_url="", deployment_replicas=2, require_redis=False)
        with pytest.raises(RuntimeError, match="Split-brain guard"):
            await multi.start()

        required_down = UnifiedCollisionController(
            redis_url="redis://unreachable:6379/0",
            require_redis=True,
            redis_client_factory=lambda _: _FakeRedis(reachable=False),
        )
        with pytest.raises(RuntimeError, match="Split-brain guard"):
            await required_down.start()

    asyncio.run(scenario())
