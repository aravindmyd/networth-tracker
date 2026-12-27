"""Shared rate-limit store and sliding-window limiters.

The limiter records request/attempt timestamps in a sliding window. By default it uses an
in-process, thread-safe store (single-worker development fallback). Set
``WT_RATE_LIMIT_REDIS_URL`` to a Redis/Redis-compatible server to share limits across
workers/instances; Redis operations are atomic Lua scripts so concurrent requests cannot
race past a limit. Redis uses the server's own clock (``TIME``) for window arithmetic, so
worker clock skew cannot over-block or bypass limits. Redis keys are namespaced by limiter
name and a SHA-256 digest of the client identity, and expire via TTL cleanup. The Lua
script touches one key (Redis Cluster safe); namespace-wide ``clear()`` is a test/helper
operation using SCAN + multi-key DELETE and is not Cluster-safe.

If a shared store is configured but unavailable, operations raise
``RateLimitUnavailableError`` and callers fail closed (HTTP 503) rather than silently
falling back to per-worker limits. Logs/errors never include the configured URL, credentials
or client identities.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import ipaddress
import logging
import math
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import redis.asyncio as aioredis

from wealthtracker.config import Settings

logger = logging.getLogger(__name__)

RATE_LIMIT_UNAVAILABLE_DETAIL = "Rate limiting is temporarily unavailable."


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Result of checking/consuming one slot in a sliding window."""

    allowed: bool
    limit: int
    remaining: int
    # Seconds until the oldest recorded attempt leaves the window (0 when none).
    reset_after: int
    # Seconds until another attempt is allowed when blocked; None when allowed.
    retry_after: int | None = None


class RateLimitStore(Protocol):
    async def consume(
        self, namespace: str, key: str, *, limit: int, window_seconds: int
    ) -> RateLimitDecision: ...

    async def peek(
        self, namespace: str, key: str, *, limit: int, window_seconds: int
    ) -> RateLimitDecision: ...

    async def reset(self, namespace: str, key: str) -> None: ...

    async def clear(self, namespace: str | None = None) -> None: ...

    async def ping(self) -> None: ...

    async def aclose(self) -> None: ...


class RateLimitUnavailableError(RuntimeError):
    """The configured shared rate-limit store could not be reached or failed."""


def _seconds(seconds: float) -> int:
    return max(0, math.ceil(seconds))


def normalize_client_ip(host: str | None) -> str:
    """Canonicalize IPv4/IPv6 client addresses (fallback to raw text/unknown)."""
    raw = (host or "").strip()
    if not raw:
        return "unknown"
    try:
        return ipaddress.ip_address(raw).compressed
    except ValueError:
        return raw


@dataclass(slots=True)
class _Bucket:
    timestamps: list[float]
    window_seconds: int


class InMemoryRateLimitStore:
    """Thread-safe in-process sliding-window store (single-worker fallback).

    Memory is bounded by per-key timestamps, global timestamps, namespace key count and
    global key count. Least-recently-used keys are evicted (after pruning expired buckets),
    so an active key is not discarded ahead of newer inactive keys.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        max_keys_per_namespace: int = 10_000,
        max_total_keys: int = 50_000,
        # Covers the largest configurable limiter limit (oauth token 100,000); the global
        # max_total_entries cap still bounds total in-memory timestamps.
        max_entries_per_key: int = 100_000,
        max_total_entries: int = 100_000,
    ) -> None:
        self._clock = clock or time.monotonic
        self._entries: OrderedDict[tuple[str, str], _Bucket] = OrderedDict()
        self._namespace_counts: dict[str, int] = {}
        self._lock = threading.Lock()
        self._total_entries = 0
        self._max_keys_per_namespace = max(1, max_keys_per_namespace)
        self._max_total_keys = max(1, max_total_keys)
        self._max_total_entries = max(1, max_total_entries)
        self._max_entries_per_key = max(
            1, min(max_entries_per_key, self._max_total_entries)
        )

    @staticmethod
    def _prune_timestamps(
        timestamps: list[float], now: float, window_seconds: int
    ) -> list[float]:
        cutoff = now - window_seconds
        return [stamp for stamp in timestamps if stamp > cutoff]

    def _remove_key(self, namespace: str, key: str) -> None:
        bucket = self._entries.pop((namespace, key), None)
        if bucket is None:
            return
        self._total_entries = max(0, self._total_entries - len(bucket.timestamps))
        count = self._namespace_counts.get(namespace, 0) - 1
        if count > 0:
            self._namespace_counts[namespace] = count
        else:
            self._namespace_counts.pop(namespace, None)

    def _prune_expired(self, now: float) -> None:
        for namespace, key in list(self._entries):
            bucket = self._entries.get((namespace, key))
            if bucket is None:
                continue
            old_count = len(bucket.timestamps)
            bucket.timestamps = self._prune_timestamps(
                bucket.timestamps, now, bucket.window_seconds
            )
            self._total_entries += len(bucket.timestamps) - old_count
            if not bucket.timestamps:
                self._remove_key(namespace, key)

    def _evict_lru(
        self, protected: tuple[str, str], namespace: str | None = None
    ) -> bool:
        for candidate in list(self._entries):
            if candidate == protected:
                continue
            if namespace is not None and candidate[0] != namespace:
                continue
            self._remove_key(*candidate)
            return True
        return False

    def _enforce_bounds(
        self, namespace: str, protected: tuple[str, str], now: float
    ) -> None:
        if (
            self._total_entries > self._max_total_entries
            or len(self._entries) > self._max_total_keys
            or self._namespace_counts.get(namespace, 0) > self._max_keys_per_namespace
        ):
            self._prune_expired(now)
        while self._namespace_counts.get(namespace, 0) > self._max_keys_per_namespace:
            if not self._evict_lru(protected, namespace=namespace):
                break
        while (
            self._total_entries > self._max_total_entries
            or len(self._entries) > self._max_total_keys
        ):
            if not self._evict_lru(protected):
                break

    def _consume_sync(
        self,
        namespace: str,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        record: bool,
    ) -> RateLimitDecision:
        if limit <= 0:
            return RateLimitDecision(True, limit, 0, 0, None)
        tuple_key = (namespace, key)
        effective_limit = min(limit, self._max_entries_per_key)
        with self._lock:
            now = float(self._clock())
            bucket = self._entries.get(tuple_key)
            if bucket is not None:
                old_count = len(bucket.timestamps)
                bucket.timestamps = self._prune_timestamps(
                    bucket.timestamps, now, window_seconds
                )
                self._total_entries += len(bucket.timestamps) - old_count
                bucket.window_seconds = window_seconds
                self._entries.move_to_end(tuple_key)
            entries = bucket.timestamps if bucket is not None else []

            if len(entries) >= effective_limit:
                if bucket is not None and entries:
                    self._entries[tuple_key] = bucket
                reset_after = _seconds(entries[0] + window_seconds - now)
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    reset_after=reset_after,
                    retry_after=max(1, reset_after),
                )

            if record:
                if bucket is None:
                    bucket = _Bucket([], window_seconds)
                    self._entries[tuple_key] = bucket
                    self._namespace_counts[namespace] = (
                        self._namespace_counts.get(namespace, 0) + 1
                    )
                else:
                    self._entries.move_to_end(tuple_key)
                bucket.timestamps.append(now)
                self._total_entries += 1
                self._enforce_bounds(namespace, tuple_key, now)
                entries = bucket.timestamps
            else:
                if bucket is None:
                    return RateLimitDecision(
                        True, limit, max(0, limit), 0, None
                    )
                self._entries.move_to_end(tuple_key)
                if not bucket.timestamps:
                    self._remove_key(namespace, key)
                    entries = []
                    return RateLimitDecision(
                        True, limit, max(0, limit), 0, None
                    )
                self._entries[tuple_key] = bucket

            reset_after = (
                _seconds(entries[0] + window_seconds - now) if entries else 0
            )
            remaining = max(0, effective_limit - len(entries))
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=remaining,
                reset_after=reset_after,
                retry_after=None,
            )

    async def consume(
        self, namespace: str, key: str, *, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        return self._consume_sync(
            namespace, key, limit=limit, window_seconds=window_seconds, record=True
        )

    async def peek(
        self, namespace: str, key: str, *, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        return self._consume_sync(
            namespace, key, limit=limit, window_seconds=window_seconds, record=False
        )

    async def reset(self, namespace: str, key: str) -> None:
        with self._lock:
            self._remove_key(namespace, key)

    def clear_sync(self, namespace: str | None = None) -> None:
        with self._lock:
            if namespace is None:
                self._entries.clear()
                self._namespace_counts.clear()
                self._total_entries = 0
                return
            for ns, key in list(self._entries):
                if ns == namespace:
                    self._remove_key(ns, key)

    async def clear(self, namespace: str | None = None) -> None:
        self.clear_sync(namespace)

    async def ping(self) -> None:
        return None

    async def aclose(self) -> None:
        return None


_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local member = ARGV[3]
local record = ARGV[4]

if limit <= 0 then
    return {1, 0, 0, 0}
end

local redis_time = redis.call('TIME')
local now_ms = tonumber(redis_time[1]) * 1000 + math.floor(tonumber(redis_time[2]) / 1000)

local cutoff = now_ms - window_ms
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local oldest_ms = now_ms
    if oldest[2] then
        oldest_ms = tonumber(oldest[2])
    end
    local retry_ms = oldest_ms + window_ms - now_ms
    if retry_ms < 0 then
        retry_ms = 0
    end
    return {0, 0, retry_ms, retry_ms}
end

if record == '1' then
    redis.call('ZADD', key, now_ms, member)
    redis.call('PEXPIRE', key, window_ms)
    count = count + 1
end

local reset_ms = 0
local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
if oldest[2] then
    reset_ms = tonumber(oldest[2]) + window_ms - now_ms
    if reset_ms < 0 then
        reset_ms = 0
    end
end
local remaining = limit - count
if remaining < 0 then
    remaining = 0
end
return {1, remaining, reset_ms, 0}
"""


class RedisRateLimitStore:
    """Redis/Redis-compatible shared store using one atomic sliding-window Lua script.

    Window timestamps come from Redis ``TIME`` inside the script; client/worker clocks are
    never used. The Lua operation touches one key and is Redis Cluster safe. Namespace-wide
    ``clear()`` uses SCAN + multi-key DELETE and is intended for tests/administration only,
    not Redis Cluster (CROSSSLOT).
    """

    def __init__(
        self,
        client: Any,
        *,
        prefix: str = "wealthtracker:ratelimit",
        timeout_seconds: float = 2.0,
    ) -> None:
        self._client = client
        self._prefix = prefix.strip().strip(":") or "wealthtracker:ratelimit"
        self._timeout = timeout_seconds

    def _redis_key(self, namespace: str, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return f"{self._prefix}:{namespace}:{digest}"

    def _unavailable(self, operation: str, exc: BaseException) -> RateLimitUnavailableError:
        # Never log the URL, credentials, raw client key or exception text (which may echo
        # connection details); the exception class is enough for operators.
        logger.error(
            "Shared rate-limit store unavailable during %s (%s)",
            operation,
            type(exc).__name__,
        )
        return RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL)

    def _parse_result(self, result: Any, *, limit: int) -> RateLimitDecision:
        try:
            allowed, remaining, reset_ms, retry_ms = (int(value) for value in result)
        except (TypeError, ValueError) as exc:
            raise self._unavailable("parse", exc) from None
        if not allowed:
            retry_after = max(1, math.ceil(retry_ms / 1000))
            return RateLimitDecision(
                allowed=False,
                limit=limit,
                remaining=0,
                reset_after=_seconds(retry_ms / 1000),
                retry_after=retry_after,
            )
        return RateLimitDecision(
            allowed=True,
            limit=limit,
            remaining=remaining,
            reset_after=_seconds(reset_ms / 1000),
            retry_after=None,
        )

    async def _consume_or_peek(
        self,
        namespace: str,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        record: bool,
    ) -> RateLimitDecision:
        if limit <= 0:
            return RateLimitDecision(True, limit, 0, 0, None)
        operation = "consume" if record else "peek"
        member = uuid.uuid4().hex if record else ""
        redis_key = self._redis_key(namespace, key)
        args = (
            str(limit),
            str(max(1, window_seconds) * 1000),
            member,
            "1" if record else "0",
        )
        try:
            result = await asyncio.wait_for(
                self._client.eval(_SLIDING_WINDOW_LUA, 1, redis_key, *args),
                timeout=self._timeout,
            )
        except Exception as exc:
            raise self._unavailable(operation, exc) from None
        return self._parse_result(result, limit=limit)

    async def consume(
        self, namespace: str, key: str, *, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        return await self._consume_or_peek(
            namespace, key, limit=limit, window_seconds=window_seconds, record=True
        )

    async def peek(
        self, namespace: str, key: str, *, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        return await self._consume_or_peek(
            namespace, key, limit=limit, window_seconds=window_seconds, record=False
        )

    async def reset(self, namespace: str, key: str) -> None:
        try:
            await asyncio.wait_for(
                self._client.delete(self._redis_key(namespace, key)),
                timeout=self._timeout,
            )
        except Exception as exc:
            raise self._unavailable("reset", exc) from None

    async def clear(self, namespace: str | None = None) -> None:
        scope = f"{self._prefix}:{namespace}" if namespace is not None else self._prefix
        pattern = f"{scope}:*"

        async def _clear() -> None:
            keys = [key async for key in self._client.scan_iter(match=pattern, count=500)]
            if keys:
                await self._client.delete(*keys)

        try:
            await asyncio.wait_for(_clear(), timeout=self._timeout)
        except Exception as exc:
            raise self._unavailable("clear", exc) from None

    async def ping(self) -> None:
        try:
            await asyncio.wait_for(self._client.ping(), timeout=self._timeout)
        except Exception as exc:
            raise self._unavailable("ping", exc) from None

    async def aclose(self) -> None:
        close = getattr(self._client, "aclose", None) or getattr(
            self._client, "close", None
        )
        if close is None:
            return
        try:
            result = close()
            if inspect.isawaitable(result):
                await result
        except Exception as exc:  # pragma: no cover - shutdown best effort
            logger.warning(
                "Failed to close shared rate-limit store client (%s)",
                type(exc).__name__,
            )


def build_rate_limit_store(
    settings: Settings, *, redis_client: Any | None = None
) -> RateLimitStore:
    """Select the shared Redis store when configured, else the in-memory fallback."""
    url = settings.rate_limit_redis_url.get_secret_value().strip()
    if not url:
        return InMemoryRateLimitStore()
    client = redis_client
    if client is None:
        try:
            client = aioredis.from_url(
                url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=settings.rate_limit_redis_timeout_seconds,
                socket_timeout=settings.rate_limit_redis_timeout_seconds,
                retry_on_timeout=False,
            )
        except Exception as exc:
            # Never include the URL/exception text (it may contain credentials).
            logger.error(
                "Shared rate-limit store unavailable during build (%s)",
                type(exc).__name__,
            )
            raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL) from None
    return RedisRateLimitStore(
        client,
        prefix=settings.rate_limit_redis_prefix,
        timeout_seconds=settings.rate_limit_redis_timeout_seconds,
    )


_default_store: RateLimitStore | None = None


def get_rate_limit_store() -> RateLimitStore:
    global _default_store
    if _default_store is None:
        try:
            _default_store = build_rate_limit_store(Settings())
        except RateLimitUnavailableError:
            raise
        except Exception as exc:
            # Config/build failures at lazy first use still fail closed (never 500/traceback).
            logger.error(
                "Shared rate-limit store unavailable during configuration (%s)",
                type(exc).__name__,
            )
            raise RateLimitUnavailableError(RATE_LIMIT_UNAVAILABLE_DETAIL) from None
    return _default_store


def set_rate_limit_store(store: RateLimitStore | None) -> None:
    """Install a store for the global limiters (tests/startup); None resets lazy default."""
    global _default_store
    _default_store = store


async def initialize_rate_limit_store(settings: Settings) -> RateLimitStore:
    """Build the configured store and verify it is reachable (called during startup)."""
    store = build_rate_limit_store(settings)
    set_rate_limit_store(store)
    try:
        await store.ping()
    except RateLimitUnavailableError:
        await close_rate_limit_store()
        raise
    return store


async def ping_rate_limit_store() -> None:
    """Ping the active store (used by /health); raises RateLimitUnavailableError on failure."""
    await get_rate_limit_store().ping()


async def close_rate_limit_store() -> None:
    global _default_store
    store = _default_store
    _default_store = None
    if store is not None:
        await store.aclose()


class RateLimiter:
    """Named limiter facade over a shared-by-default store."""

    def __init__(self, name: str = "default", *, store: RateLimitStore | None = None) -> None:
        self.name = name
        self._store = store

    def _backend(self) -> RateLimitStore:
        return self._store if self._store is not None else get_rate_limit_store()

    async def hit(
        self, key: str, *, max_requests: int, window_seconds: int
    ) -> RateLimitDecision:
        """Atomically check and (when below the limit) record one attempt."""
        if max_requests <= 0:
            return RateLimitDecision(True, max_requests, 0, 0, None)
        return await self._backend().consume(
            self.name, key, limit=max_requests, window_seconds=window_seconds
        )

    async def peek(
        self, key: str, *, max_requests: int, window_seconds: int
    ) -> RateLimitDecision:
        if max_requests <= 0:
            return RateLimitDecision(True, max_requests, 0, 0, None)
        return await self._backend().peek(
            self.name, key, limit=max_requests, window_seconds=window_seconds
        )

    async def retry_after(
        self, key: str, *, max_attempts: int, window_seconds: int
    ) -> int | None:
        if max_attempts <= 0:
            return None
        decision = await self.peek(
            key, max_requests=max_attempts, window_seconds=window_seconds
        )
        return decision.retry_after

    async def reset(self, key: str) -> None:
        await self._backend().reset(self.name, key)

    async def reset_best_effort(self, key: str) -> None:
        """Clear a post-success key without turning a successful action into 503."""
        try:
            await self._backend().reset(self.name, key)
        except RateLimitUnavailableError as exc:
            logger.warning(
                "Rate-limit reset skipped after successful action (%s, %s)",
                self.name,
                type(exc).__name__,
            )

    def clear_all(self) -> None:
        """Test helper: clear this limiter's namespace in the in-memory fallback store."""
        store = self._backend()
        clear_sync = getattr(store, "clear_sync", None)
        if clear_sync is None:
            raise RuntimeError(
                "clear_all() only supports the in-memory fallback store; "
                "use await aclear_all() for a shared store"
            )
        clear_sync(self.name)

    async def aclear_all(self) -> None:
        """Clear this limiter's namespace in any configured store."""
        await self._backend().clear(self.name)


# Historical name kept for imports compatibility; limiters are now named explicitly.
LoginRateLimiter = RateLimiter

login_rate_limiter = RateLimiter("login")
password_reset_request_limiter = RateLimiter("password-reset-request")
password_reset_confirm_limiter = RateLimiter("password-reset-confirm")
invite_create_limiter = RateLimiter("invite-create")
invite_accept_limiter = RateLimiter("invite-accept")
full_restore_rate_limiter = RateLimiter("full-restore")
api_rate_limiter = RateLimiter("api")
api_token_rate_limiter = RateLimiter("api-token")

__all__ = [
    "InMemoryRateLimitStore",
    "LoginRateLimiter",
    "RATE_LIMIT_UNAVAILABLE_DETAIL",
    "RateLimitDecision",
    "RateLimitStore",
    "RateLimitUnavailableError",
    "RateLimiter",
    "RedisRateLimitStore",
    "api_rate_limiter",
    "api_token_rate_limiter",
    "full_restore_rate_limiter",
    "build_rate_limit_store",
    "close_rate_limit_store",
    "get_rate_limit_store",
    "initialize_rate_limit_store",
    "invite_accept_limiter",
    "invite_create_limiter",
    "login_rate_limiter",
    "normalize_client_ip",
    "password_reset_confirm_limiter",
    "password_reset_request_limiter",
    "ping_rate_limit_store",
    "set_rate_limit_store",
]
