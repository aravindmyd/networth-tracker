"""Shared/in-memory rate-limit store unit tests (no live Redis)."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

import fakeredis._helpers as fake_helpers
import fakeredis.aioredis
import fakeredis.commands_mixins.server_mixin as fake_server_mixin
import pytest
from fakeredis import FakeServer

import wealthtracker.auth.rate_limit as rate_limit_module
from wealthtracker.auth.rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    InMemoryRateLimitStore,
    RateLimiter,
    RateLimitUnavailableError,
    RedisRateLimitStore,
    build_rate_limit_store,
    close_rate_limit_store,
    get_rate_limit_store,
    initialize_rate_limit_store,
)
from wealthtracker.config import Settings


class ManualClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture()
async def redis_stores(monkeypatch):
    server = FakeServer()
    clock = ManualClock(1_700_000_000.0)
    # Control the fake Redis server's TIME/expiry clock (not a client-side store clock).
    fake_time = SimpleNamespace(time=clock)
    monkeypatch.setattr(fake_helpers, "time", fake_time)
    monkeypatch.setattr(fake_server_mixin, "time", fake_time)
    client_a = fakeredis.aioredis.FakeRedis(server=server, decode_responses=True)
    client_b = fakeredis.aioredis.FakeRedis(server=server, decode_responses=True)
    store_a = RedisRateLimitStore(client_a, prefix="wt-unit", timeout_seconds=1.0)
    store_b = RedisRateLimitStore(client_b, prefix="wt-unit", timeout_seconds=1.0)
    try:
        yield server, clock, store_a, store_b, client_a, client_b
    finally:
        await store_a.aclose()
        await store_b.aclose()


async def test_in_memory_sliding_window_remaining_reset_and_retry_after():
    clock = ManualClock(100.0)
    store = InMemoryRateLimitStore(clock=clock)

    first = await store.consume("login", "key", limit=2, window_seconds=10)
    assert first.allowed is True
    assert (first.limit, first.remaining, first.reset_after, first.retry_after) == (
        2,
        1,
        10,
        None,
    )
    clock.advance(2)
    second = await store.consume("login", "key", limit=2, window_seconds=10)
    assert second.allowed is True
    assert (second.remaining, second.reset_after, second.retry_after) == (0, 8, None)

    clock.advance(3)
    blocked = await store.consume("login", "key", limit=2, window_seconds=10)
    assert blocked.allowed is False
    assert (blocked.remaining, blocked.reset_after, blocked.retry_after) == (0, 5, 5)
    peeked = await store.peek("login", "key", limit=2, window_seconds=10)
    assert peeked.allowed is False
    assert peeked.retry_after == 5

    clock.advance(5)
    # First entry (t=100) expired at t=110; the second (t=102) remains and one slot frees.
    allowed = await store.peek("login", "key", limit=2, window_seconds=10)
    assert allowed.allowed is True
    assert (allowed.remaining, allowed.reset_after, allowed.retry_after) == (1, 2, None)
    consumed = await store.consume("login", "key", limit=2, window_seconds=10)
    assert consumed.allowed is True
    assert consumed.remaining == 0
    assert consumed.reset_after == 2


async def test_in_memory_peek_does_not_record_reset_and_unlimited_behavior():
    store = InMemoryRateLimitStore(clock=ManualClock(0.0))
    peeked = await store.peek("login", "k", limit=1, window_seconds=30)
    assert peeked.allowed is True
    assert (peeked.remaining, peeked.reset_after, peeked.retry_after) == (1, 0, None)
    assert (await store.consume("login", "k", limit=1, window_seconds=30)).allowed is True
    assert (await store.consume("login", "k", limit=1, window_seconds=30)).allowed is False
    await store.reset("login", "k")
    assert (await store.consume("login", "k", limit=1, window_seconds=30)).allowed is True
    # Non-positive limit means unlimited/disabled, matching the previous limiter behavior.
    unlimited = await store.consume("login", "other", limit=0, window_seconds=30)
    assert unlimited.allowed is True
    assert unlimited.retry_after is None


async def test_in_memory_namespaces_keys_and_clear_are_isolated():
    store = InMemoryRateLimitStore(clock=ManualClock(0.0))
    assert (await store.consume("login", "same", limit=1, window_seconds=60)).allowed
    assert (await store.consume("reset", "same", limit=1, window_seconds=60)).allowed
    assert (await store.consume("login", "other", limit=1, window_seconds=60)).allowed
    assert not (await store.consume("login", "same", limit=1, window_seconds=60)).allowed

    await store.clear("login")
    assert (await store.consume("login", "same", limit=1, window_seconds=60)).allowed
    assert not (await store.consume("reset", "same", limit=1, window_seconds=60)).allowed
    await store.clear()
    assert (await store.consume("reset", "same", limit=1, window_seconds=60)).allowed


async def test_in_memory_registry_shares_named_namespace_and_bounds_memory():
    clock = ManualClock(0.0)
    store = InMemoryRateLimitStore(clock=clock, max_keys_per_namespace=2)
    login_a = RateLimiter("login", store=store)
    login_b = RateLimiter("login", store=store)
    reset = RateLimiter("reset", store=store)

    assert (await login_a.hit("ip|email", max_requests=1, window_seconds=60)).allowed
    blocked = await login_b.hit("ip|email", max_requests=1, window_seconds=60)
    assert blocked.allowed is False
    assert blocked.retry_after == 60
    assert (await reset.hit("ip|email", max_requests=1, window_seconds=60)).allowed
    await login_a.reset("ip|email")
    assert (await login_b.hit("ip|email", max_requests=1, window_seconds=60)).allowed

    # Inserting more keys than the bound evicts oldest keys instead of growing forever.
    login_c = RateLimiter("bounded", store=store)
    for key in ("k1", "k2", "k3"):
        assert (await login_c.hit(key, max_requests=1, window_seconds=60)).allowed
    assert (await login_c.hit("k1", max_requests=1, window_seconds=60)).allowed


async def test_in_memory_shared_store_concurrent_consume_is_atomic():
    store = InMemoryRateLimitStore(clock=ManualClock(1000.0))
    limiter = RateLimiter("api", store=store)
    decisions = await asyncio.gather(
        *[
            limiter.hit("same-key", max_requests=5, window_seconds=60)
            for _ in range(30)
        ]
    )
    allowed = [decision for decision in decisions if decision.allowed]
    blocked = [decision for decision in decisions if not decision.allowed]
    assert len(allowed) == 5
    assert len(blocked) == 25
    assert sorted(decision.remaining for decision in allowed) == [0, 1, 2, 3, 4]
    assert all((decision.retry_after or 0) >= 1 for decision in blocked)


async def test_redis_store_sliding_window_ttl_key_hashing_and_isolation(redis_stores):
    _server, clock, store_a, store_b, client_a, _client_b = redis_stores
    email_key = "127.0.0.1|alice@example.com"
    first = await store_a.consume("login", email_key, limit=2, window_seconds=10)
    assert first.allowed is True
    assert (first.limit, first.remaining, first.reset_after, first.retry_after) == (
        2,
        1,
        10,
        None,
    )

    keys = [key async for key in client_a.scan_iter(match="wt-unit:*")]
    assert len(keys) == 1
    redis_key = keys[0]
    assert redis_key.startswith("wt-unit:login:")
    assert "alice" not in redis_key and "127.0.0.1" not in redis_key
    pttl = await client_a.pttl(redis_key)
    assert 0 < pttl <= 10_000

    clock.advance(2)
    second = await store_a.consume("login", email_key, limit=2, window_seconds=10)
    assert second.allowed is True
    assert (second.remaining, second.reset_after, second.retry_after) == (0, 8, None)
    clock.advance(3)
    blocked = await store_a.consume("login", email_key, limit=2, window_seconds=10)
    assert blocked.allowed is False
    assert (blocked.remaining, blocked.reset_after, blocked.retry_after) == (0, 5, 5)
    peeked = await store_b.peek("login", email_key, limit=2, window_seconds=10)
    assert peeked.allowed is False
    assert peeked.retry_after == 5
    assert await client_a.zcard(redis_key) == 2

    clock.advance(5)
    # First zset member expired; peek sees one remaining slot without recording.
    peek_open = await store_b.peek("login", email_key, limit=2, window_seconds=10)
    assert peek_open.allowed is True
    assert (peek_open.remaining, peek_open.reset_after) == (1, 2)
    assert await client_a.zcard(redis_key) == 1
    consumed = await store_b.consume("login", email_key, limit=2, window_seconds=10)
    assert consumed.allowed is True
    assert consumed.remaining == 0

    # Namespace and key isolation, shared across two store/client instances.
    assert (await store_a.consume("login", "other", limit=1, window_seconds=60)).allowed
    assert (await store_a.consume("reset", email_key, limit=1, window_seconds=60)).allowed
    assert not (
        await store_b.consume("login", "other", limit=1, window_seconds=60)
    ).allowed
    await store_b.reset("login", "other")
    assert (await store_a.consume("login", "other", limit=1, window_seconds=60)).allowed


async def test_redis_store_clear_removes_only_requested_namespace(redis_stores):
    _server, _clock, store_a, store_b, _client_a, _client_b = redis_stores
    assert (await store_a.consume("login", "k", limit=1, window_seconds=60)).allowed
    assert (await store_a.consume("reset", "k", limit=1, window_seconds=60)).allowed
    assert not (await store_b.consume("login", "k", limit=1, window_seconds=60)).allowed

    await store_b.clear("login")
    assert (await store_a.consume("login", "k", limit=1, window_seconds=60)).allowed
    assert not (await store_a.consume("reset", "k", limit=1, window_seconds=60)).allowed
    await store_b.clear()
    assert (await store_a.consume("reset", "k", limit=1, window_seconds=60)).allowed


async def test_redis_store_multi_worker_concurrent_hits_are_atomic(redis_stores):
    _server, _clock, store_a, store_b, client_a, _client_b = redis_stores
    worker_a = RateLimiter("api", store=store_a)
    worker_b = RateLimiter("api", store=store_b)
    decisions = await asyncio.gather(
        *[
            (worker_a if index % 2 == 0 else worker_b).hit(
                "shared-bearer", max_requests=5, window_seconds=60
            )
            for index in range(40)
        ]
    )
    allowed = [decision for decision in decisions if decision.allowed]
    blocked = [decision for decision in decisions if not decision.allowed]
    assert len(allowed) == 5
    assert len(blocked) == 35
    assert sorted(decision.remaining for decision in allowed) == [0, 1, 2, 3, 4]
    assert all((decision.retry_after or 0) >= 1 for decision in blocked)
    keys = [key async for key in client_a.scan_iter(match="wt-unit:api:*")]
    assert len(keys) == 1
    assert await client_a.zcard(keys[0]) == 5


class _FailingRedis:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    async def eval(self, *_args: Any, **_kwargs: Any) -> Any:
        raise self.exc


class _HangingRedis:
    async def eval(self, *_args: Any, **_kwargs: Any) -> Any:
        await asyncio.sleep(1)
        return [1, 0, 0, 0]


async def test_redis_store_failure_is_generic_and_does_not_leak_secrets(caplog):
    secret = "supersecret-redis-password"
    failure = ConnectionError(f"cannot connect to redis://:{secret}@redis.internal:6379/0")
    store = RedisRateLimitStore(_FailingRedis(failure), timeout_seconds=0.5)

    with caplog.at_level(logging.ERROR), pytest.raises(RateLimitUnavailableError) as exc:
        await store.consume("login", "alice@example.com", limit=5, window_seconds=60)
    assert str(exc.value) == RATE_LIMIT_UNAVAILABLE_DETAIL
    assert secret not in str(exc.value)
    assert secret not in caplog.text
    assert "redis://" not in caplog.text
    assert "alice@example.com" not in caplog.text
    assert "ConnectionError" in caplog.text

    # Timeouts are wrapped the same way (fail closed, no secret details).
    slow = RedisRateLimitStore(_HangingRedis(), timeout_seconds=0.01)
    with pytest.raises(RateLimitUnavailableError) as timeout_exc:
        await slow.consume("login", "k", limit=1, window_seconds=60)
    assert str(timeout_exc.value) == RATE_LIMIT_UNAVAILABLE_DETAIL


async def test_redis_store_reset_and_clear_failures_are_wrapped():
    class _FailingAll(_FailingRedis):
        async def delete(self, *_args: Any, **_kwargs: Any) -> Any:
            raise self.exc

    store = RedisRateLimitStore(_FailingAll(ConnectionError("down")), timeout_seconds=0.5)
    with pytest.raises(RateLimitUnavailableError):
        await store.reset("login", "k")
    with pytest.raises(RateLimitUnavailableError):
        await store.clear("login")


async def test_build_rate_limit_store_selects_fallback_or_redis():
    fallback = build_rate_limit_store(Settings(_env_file=None))
    assert isinstance(fallback, InMemoryRateLimitStore)
    await fallback.aclose()

    client = fakeredis.aioredis.FakeRedis(server=FakeServer(), decode_responses=True)
    settings = Settings(
        _env_file=None,
        rate_limit_redis_url="redis://:secret@redis.example:6380/1",
        rate_limit_redis_prefix="custom-prefix:",
        rate_limit_redis_timeout_seconds=1.5,
    )
    assert settings.rate_limit_redis_configured is True
    store = build_rate_limit_store(settings, redis_client=client)
    try:
        assert isinstance(store, RedisRateLimitStore)
        assert store._prefix == "custom-prefix"
        decision = await store.consume("api", "key", limit=1, window_seconds=60)
        assert decision.allowed is True
    finally:
        await store.aclose()


async def test_in_memory_bounds_timestamps_lru_and_active_key_protection():
    clock = ManualClock(100.0)
    store = InMemoryRateLimitStore(
        clock=clock,
        max_keys_per_namespace=2,
        max_total_keys=10,
        max_entries_per_key=2,
        max_total_entries=5,
    )
    capped = RateLimiter("capped", store=store)
    # Hard per-key cap (2) blocks even when a larger limit is requested.
    assert (await capped.hit("k", max_requests=10, window_seconds=60)).allowed
    assert (await capped.hit("k", max_requests=10, window_seconds=60)).allowed
    capped_blocked = await capped.hit("k", max_requests=10, window_seconds=60)
    assert capped_blocked.allowed is False
    assert capped_blocked.retry_after == 60

    # LRU eviction: spoofing an access to the active key moves it to the end, so a newer
    # inactive key is evicted instead of the active key.
    lru = RateLimiter("lru", store=store)
    assert (await lru.hit("a", max_requests=1, window_seconds=60)).allowed
    assert (await lru.hit("b", max_requests=1, window_seconds=60)).allowed
    assert (await lru.peek("a", max_requests=1, window_seconds=60)).allowed is False
    assert (await lru.hit("c", max_requests=1, window_seconds=60)).allowed
    assert (await lru.peek("a", max_requests=1, window_seconds=60)).allowed is False
    assert (await lru.peek("b", max_requests=1, window_seconds=60)).allowed is True

    # Global timestamp cap evicts least-recently-used keys across namespaces.
    global_store = InMemoryRateLimitStore(
        clock=clock,
        max_keys_per_namespace=10,
        max_total_keys=10,
        max_entries_per_key=3,
        max_total_entries=3,
    )
    for namespace in ("n1", "n2", "n3"):
        assert (
            await global_store.consume(
                namespace, "k", limit=3, window_seconds=60
            )
        ).allowed
    assert (
        await global_store.consume("n4", "k", limit=3, window_seconds=60)
    ).allowed
    assert sum(len(bucket.timestamps) for bucket in global_store._entries.values()) <= 3
    assert len(global_store._entries) == 3
    assert ("n1", "k") not in global_store._entries
    assert ("n4", "k") in global_store._entries
    peek_n4 = await global_store.peek("n4", "k", limit=3, window_seconds=60)
    assert peek_n4.allowed is True
    assert peek_n4.remaining == 2


async def test_redis_store_uses_redis_server_time_not_worker_clock(
    redis_stores, monkeypatch
):
    _server, clock, store_a, store_b, _client_a, _client_b = redis_stores
    # Worker/app clocks are deliberately skewed; the Lua script must use Redis TIME.
    monkeypatch.setattr(rate_limit_module.time, "time", lambda: 9_999_999_999.0)

    first = await store_a.consume("login", "k", limit=2, window_seconds=10)
    assert (first.allowed, first.reset_after) == (True, 10)
    clock.advance(2)
    second = await store_b.consume("login", "k", limit=2, window_seconds=10)
    assert (second.allowed, second.remaining, second.reset_after) == (True, 0, 8)
    clock.advance(3)
    monkeypatch.setattr(rate_limit_module.time, "time", lambda: 0.0)
    blocked = await store_a.consume("login", "k", limit=2, window_seconds=10)
    assert blocked.allowed is False
    assert (blocked.reset_after, blocked.retry_after) == (5, 5)
    clock.advance(5)
    assert (await store_b.consume("login", "k", limit=2, window_seconds=10)).allowed


async def test_redis_store_ping_and_build_failure_are_generic(monkeypatch, caplog):
    client = fakeredis.aioredis.FakeRedis(server=FakeServer(), decode_responses=True)
    store = RedisRateLimitStore(client, prefix="wt-ping", timeout_seconds=1.0)
    try:
        await store.ping()
    finally:
        await store.aclose()

    class FailingPing:
        async def ping(self):
            raise ConnectionError("redis://:supersecret@redis.internal:6379/0 down")

        async def eval(self, *_args, **_kwargs):
            raise AssertionError("not used")

    failing = RedisRateLimitStore(FailingPing(), timeout_seconds=0.5)
    with caplog.at_level(logging.ERROR), pytest.raises(RateLimitUnavailableError) as exc:
        await failing.ping()
    assert str(exc.value) == RATE_LIMIT_UNAVAILABLE_DETAIL
    assert "supersecret" not in caplog.text
    assert "redis://" not in caplog.text

    secret = "another-supersecret"
    settings = Settings(
        _env_file=None,
        rate_limit_redis_url=f"redis://:{secret}@redis.example:6379/0",
    )

    def broken_from_url(*_args, **_kwargs):
        raise ValueError(f"bad options for redis://:{secret}@redis.example:6379/0")

    monkeypatch.setattr(rate_limit_module.aioredis, "from_url", broken_from_url)
    caplog.clear()
    with caplog.at_level(logging.ERROR), pytest.raises(RateLimitUnavailableError) as build_exc:
        build_rate_limit_store(settings)
    assert str(build_exc.value) == RATE_LIMIT_UNAVAILABLE_DETAIL
    assert secret not in caplog.text
    assert secret not in str(build_exc.value)
    assert "ValueError" in caplog.text


async def test_initialize_and_close_rate_limit_store_ping_and_reset(monkeypatch):
    state: dict[str, Any] = {"ping_calls": 0, "closed": 0}

    class FakeStore:
        def __init__(self, *, fail_ping: bool = False) -> None:
            self.fail_ping = fail_ping

        async def consume(self, *args, **kwargs):
            raise AssertionError("unused")

        async def peek(self, *args, **kwargs):
            raise AssertionError("unused")

        async def reset(self, *args, **kwargs):
            return None

        async def clear(self, *args, **kwargs):
            return None

        async def ping(self) -> None:
            state["ping_calls"] += 1
            if self.fail_ping:
                raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

        async def aclose(self) -> None:
            state["closed"] += 1

    good = FakeStore()
    monkeypatch.setattr(rate_limit_module, "build_rate_limit_store", lambda _s: good)
    settings = Settings(_env_file=None)
    try:
        assert await initialize_rate_limit_store(settings) is good
        assert rate_limit_module._default_store is good
        assert state["ping_calls"] == 1
    finally:
        await close_rate_limit_store()
    assert rate_limit_module._default_store is None
    assert state["closed"] == 1

    failing = FakeStore(fail_ping=True)
    monkeypatch.setattr(rate_limit_module, "build_rate_limit_store", lambda _s: failing)
    with pytest.raises(RateLimitUnavailableError):
        await initialize_rate_limit_store(settings)
    assert state["ping_calls"] == 2
    assert state["closed"] == 2
    assert rate_limit_module._default_store is None


async def test_lazy_configuration_failure_is_generic_503_and_secret_free(
    monkeypatch, caplog
):
    secret = "lazy-config-secret"
    monkeypatch.setattr(rate_limit_module, "_default_store", None)

    def broken_settings():
        raise ValueError(f"bad redis://:{secret}@redis.example:6379/0?x=1")

    monkeypatch.setattr(rate_limit_module, "Settings", broken_settings)
    with caplog.at_level(logging.ERROR), pytest.raises(RateLimitUnavailableError) as exc:
        get_rate_limit_store()
    assert str(exc.value) == RATE_LIMIT_UNAVAILABLE_DETAIL
    assert secret not in str(exc.value)
    assert secret not in caplog.text
    assert "ValueError" in caplog.text


async def test_redis_store_limit_zero_short_circuits_without_store_call():
    class ExplodingRedis:
        def __init__(self):
            self.calls = 0

        async def eval(self, *_args, **_kwargs):
            self.calls += 1
            raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

    client = ExplodingRedis()
    store = RedisRateLimitStore(client, timeout_seconds=0.5)
    decision = await store.consume("api-token", "k", limit=0, window_seconds=60)
    assert decision.allowed is True
    assert decision.retry_after is None
    assert (decision.limit, decision.remaining, decision.reset_after) == (0, 0, 0)
    peeked = await store.peek("api-token", "k", limit=0, window_seconds=60)
    assert peeked.allowed is True
    assert client.calls == 0

    # Facade also avoids any backend call (including lazy construction) when disabled.
    limiter = RateLimiter("api-token", store=store)
    assert (await limiter.hit("k", max_requests=0, window_seconds=60)).allowed
    assert (await limiter.peek("k", max_requests=0, window_seconds=60)).allowed
    assert await limiter.retry_after("k", max_attempts=0, window_seconds=60) is None
    assert client.calls == 0


async def test_in_memory_per_key_cap_covers_max_configured_limit():
    store = InMemoryRateLimitStore(clock=ManualClock(100.0))
    assert store._max_entries_per_key >= Settings(_env_file=None).oauth_token_max_requests
    limiter = RateLimiter("oauth-token", store=store)
    # Previously capped at 10,000 timestamps; 10,001 requests at the configured max
    # (100,000) must all be allowed until the actual limit is reached.
    for _ in range(10_001):
        decision = await limiter.hit("k", max_requests=100_000, window_seconds=60)
        assert decision.allowed is True
    assert decision.limit == 100_000
