"""Shared rate limiting with Redis and an in-process fallback.

The Redis implementation is used when REDIS_URL is configured, so all
workers share the same counters. Without Redis the limiter uses process-local
memory for local development and tests. If Redis is configured but unavailable,
non-sensitive limits fall back to memory, while sensitive limits pass
``fail_closed=True`` and raise ``RateLimitUnavailableError`` instead.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import OrderedDict, deque
from typing import Any, Deque, Optional, Sequence

import redis
from fastapi import HTTPException

from config import REDIS_URL

logger = logging.getLogger("birge")

_NAMESPACE = "birge:rate"
_REDIS_FAILURE_COOLDOWN_SECONDS = 5.0
RATE_LIMIT_UNAVAILABLE_DETAIL = "Сервис временно недоступен. Попробуйте позже."


class RateLimitUnavailableError(RuntimeError):
    """Raised when a fail-closed limit cannot use the shared Redis store."""


# Increment and set the TTL in one atomic operation. A blocked caller must not
# extend the window, and a crash between INCR and EXPIRE must not leave a key
# without a TTL.
_RATE_LIMIT_LUA = """
local count = redis.call('INCR', KEYS[1])
if count == 1 or redis.call('TTL', KEYS[1]) < 0 then
  redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]))
end
return count
"""

# Check every limit before incrementing any counter. A rejected request must
# not consume another bucket's budget, and the check+increment must be atomic.
_RATE_LIMIT_MANY_LUA = """
local key_count = #KEYS
for i = 1, key_count do
  local limit = tonumber(ARGV[(i - 1) * 2 + 1])
  local current = tonumber(redis.call('GET', KEYS[i]) or '0')
  if current >= limit then
    return 0
  end
end
for i = 1, key_count do
  local window = tonumber(ARGV[(i - 1) * 2 + 2])
  local count = redis.call('INCR', KEYS[i])
  if count == 1 or redis.call('TTL', KEYS[i]) < 0 then
    redis.call('EXPIRE', KEYS[i], window)
  end
end
return 1
"""


class RateLimiter:
    def __init__(self, redis_url: Optional[str] = None) -> None:
        self._redis_url = (REDIS_URL if redis_url is None else redis_url).strip()
        self._client: Optional[redis.Redis] = None
        self._client_lock = threading.Lock()
        self._redis_fail_until = 0.0
        self._memory: OrderedDict[str, Deque[float]] = OrderedDict()
        self._memory_windows: dict[str, int] = {}
        self._memory_limits: dict[str, int] = {}
        self._memory_lock = threading.Lock()

    def _get_client(self) -> Optional[redis.Redis]:
        if not self._redis_url:
            return None
        if self._client is None:
            with self._client_lock:
                if self._client is None:
                    self._client = redis.Redis.from_url(
                        self._redis_url,
                        decode_responses=True,
                        protocol=2,
                        socket_connect_timeout=2,
                        socket_timeout=2,
                        max_connections=12,
                    )
        return self._client

    def get_active_client(self) -> Optional[redis.Redis]:
        """Return the Redis client only when the failure cooldown has elapsed."""
        with self._client_lock:
            if time.monotonic() < self._redis_fail_until:
                return None
        return self._get_client()

    def mark_redis_failed(self, exc: BaseException, context: str = "RateLimit") -> None:
        """Open the short Redis circuit breaker so outages do not add per-request timeouts."""
        with self._client_lock:
            self._redis_fail_until = time.monotonic() + _REDIS_FAILURE_COOLDOWN_SECONDS
        logger.warning(
            "[%s] Redis unavailable (%s); pausing Redis checks for %.0fs",
            context,
            type(exc).__name__,
            _REDIS_FAILURE_COOLDOWN_SECONDS,
        )

    @staticmethod
    def _redis_hit(client: redis.Redis, key: str, limit: int, window_seconds: int) -> bool:
        full_key = f"{_NAMESPACE}:{key}"
        count = int(client.eval(_RATE_LIMIT_LUA, 1, full_key, limit, window_seconds))
        return count <= limit

    @staticmethod
    def _redis_hit_many(
        client: redis.Redis,
        checks: Sequence[tuple[str, int, int]],
    ) -> bool:
        if not checks:
            return True
        keys = [f"{_NAMESPACE}:{key}" for key, _limit, _window in checks]
        args: list[int] = []
        for _key, limit, window_seconds in checks:
            args.extend((limit, window_seconds))
        allowed = int(client.eval(_RATE_LIMIT_MANY_LUA, len(keys), *keys, *args))
        return bool(allowed)

    def _evict_memory_locked(self, now: float, default_window: int) -> None:
        """Evict expired, then non-blocked, then oldest keys while holding ``_memory_lock``."""
        if len(self._memory) <= 2048:
            return
        for old_key in list(self._memory):
            bucket = self._memory[old_key]
            old_window = self._memory_windows.get(old_key, default_window)
            if not bucket or now - bucket[-1] >= old_window:
                self._memory.pop(old_key, None)
                self._memory_windows.pop(old_key, None)
                self._memory_limits.pop(old_key, None)
        if len(self._memory) > 2048:
            # Compare each bucket against its own limit so spraying fake IPs
            # with a looser limit cannot evict actively blocked keys.
            for old_key in list(self._memory):
                if len(self._memory) <= 2048:
                    break
                bucket = self._memory[old_key]
                old_window = self._memory_windows.get(old_key, default_window)
                while bucket and now - bucket[0] >= old_window:
                    bucket.popleft()
                key_limit = self._memory_limits.get(old_key)
                if not bucket or (key_limit is not None and len(bucket) < key_limit):
                    self._memory.pop(old_key, None)
                    self._memory_windows.pop(old_key, None)
                    self._memory_limits.pop(old_key, None)
        while len(self._memory) > 2048:
            evicted, _ = self._memory.popitem(last=False)
            self._memory_windows.pop(evicted, None)
            self._memory_limits.pop(evicted, None)

    def _memory_hit(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        with self._memory_lock:
            # Keep the fallback bounded when Redis is unavailable and many
            # distinct client IPs hit the auth endpoints.
            self._evict_memory_locked(now, window_seconds)

            bucket = self._memory.get(key)
            if bucket is None:
                bucket = deque()
                self._memory[key] = bucket
            else:
                self._memory.move_to_end(key)
            self._memory_windows[key] = max(self._memory_windows.get(key, 0), window_seconds)
            self._memory_limits[key] = limit
            while bucket and now - bucket[0] >= window_seconds:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def _memory_hit_many(self, checks: Sequence[tuple[str, int, int]]) -> bool:
        now = time.monotonic()
        with self._memory_lock:
            self._evict_memory_locked(now, 60)

            pending: list[tuple[Deque[float], str, int, int]] = []
            for key, limit, window_seconds in checks:
                if limit <= 0 or window_seconds <= 0:
                    raise ValueError("limit and window_seconds must be positive")
                bucket = self._memory.get(key)
                if bucket is None:
                    bucket = deque()
                else:
                    while bucket and now - bucket[0] >= window_seconds:
                        bucket.popleft()
                if len(bucket) >= limit:
                    return False
                pending.append((bucket, key, limit, window_seconds))
            for bucket, key, limit, window_seconds in pending:
                bucket.append(now)
                self._memory[key] = bucket
                self._memory.move_to_end(key)
                self._memory_windows[key] = max(
                    self._memory_windows.get(key, 0), window_seconds
                )
                self._memory_limits[key] = limit
            return True

    def hit_many_sync(
        self,
        checks: Sequence[tuple[str, int, int]],
        *,
        fail_closed: bool = False,
    ) -> bool:
        """Atomically check and increment several limits, all or nothing."""
        if not checks:
            return True
        merged: dict[str, tuple[int, int]] = {}
        for key, limit, window_seconds in checks:
            if limit <= 0 or window_seconds <= 0:
                raise ValueError("limit and window_seconds must be positive")
            prev = merged.get(key)
            if prev is None:
                merged[key] = (limit, window_seconds)
            else:
                merged[key] = (min(prev[0], limit), max(prev[1], window_seconds))
        normalized_checks = [(k, lim, win) for k, (lim, win) in merged.items()]

        if self._redis_url:
            try:
                client = self.get_active_client()
                if client is not None:
                    return self._redis_hit_many(client, normalized_checks)
            except Exception as exc:
                self.mark_redis_failed(exc, "RateLimit")
            if fail_closed:
                raise RateLimitUnavailableError("Shared rate limiter is unavailable")
            return self._memory_hit_many(normalized_checks)

        return self._memory_hit_many(normalized_checks)

    async def hit_many(
        self,
        checks: Sequence[tuple[str, int, int]],
        *,
        fail_closed: bool = False,
    ) -> bool:
        """Async variant of ``hit_many_sync``."""
        return await asyncio.to_thread(
            self.hit_many_sync, checks, fail_closed=fail_closed
        )

    def hit_sync(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        *,
        fail_closed: bool = False,
    ) -> bool:
        """Blocking variant for sync FastAPI routes running in a threadpool.

        With Redis configured and ``fail_closed=True``, an unavailable Redis
        raises ``RateLimitUnavailableError`` instead of using local memory.
        """
        if limit <= 0 or window_seconds <= 0:
            raise ValueError("limit and window_seconds must be positive")

        if self._redis_url:
            try:
                client = self.get_active_client()
                if client is not None:
                    return self._redis_hit(client, key, limit, window_seconds)
            except Exception as exc:
                self.mark_redis_failed(exc, "RateLimit")
            if fail_closed:
                raise RateLimitUnavailableError("Shared rate limiter is unavailable")
            return self._memory_hit(key, limit, window_seconds)

        # No Redis configured: process-local memory is the intended backend for
        # local development and tests, not an outage fallback.
        return self._memory_hit(key, limit, window_seconds)

    def release_sync(self, key: str) -> None:
        """Delete a single rate-limit/cooldown bucket (e.g. failed SOS delivery)."""
        if self._redis_url:
            try:
                client = self.get_active_client()
                if client is not None:
                    client.delete(f"{_NAMESPACE}:{key}")
            except Exception as exc:
                self.mark_redis_failed(exc, "RateLimit")
        with self._memory_lock:
            self._memory.pop(key, None)
            self._memory_windows.pop(key, None)
            self._memory_limits.pop(key, None)

    async def release(self, key: str) -> None:
        """Async variant of ``release_sync``."""
        await asyncio.to_thread(self.release_sync, key)

    async def hit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        *,
        fail_closed: bool = False,
    ) -> bool:
        """Record one request. Returns False when the limit is exhausted."""
        return await asyncio.to_thread(
            self.hit_sync,
            key,
            limit,
            window_seconds,
            fail_closed=fail_closed,
        )

    def reset_memory(self) -> None:
        """Clear the local fallback; used by tests and local tooling."""
        with self._memory_lock:
            self._memory.clear()
            self._memory_windows.clear()
            self._memory_limits.clear()
        self._redis_fail_until = 0.0

    async def close(self) -> None:
        with self._client_lock:
            client = self._client
            self._client = None
        if client is not None:
            await asyncio.to_thread(client.close)


_limiter: Optional[RateLimiter] = None
_limiter_lock = threading.Lock()


def get_rate_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        with _limiter_lock:
            if _limiter is None:
                _limiter = RateLimiter()
    return _limiter


def get_active_redis_client(limiter: Any) -> Optional[redis.Redis]:
    """Return Redis client from RateLimiter or test stub when outside cooldown."""
    if hasattr(limiter, "get_active_client"):
        return limiter.get_active_client()
    getter = getattr(limiter, "_get_client", None)
    return getter() if callable(getter) else None


def mark_limiter_redis_failed(limiter: Any, exc: BaseException, context: str) -> None:
    """Open Redis failure cooldown on limiters that support it."""
    if hasattr(limiter, "mark_redis_failed"):
        limiter.mark_redis_failed(exc, context)


async def close_rate_limiter() -> None:
    global _limiter
    limiter = _limiter
    _limiter = None
    if limiter is not None:
        await limiter.close()


def _limit_key(user_id: int, action: str) -> str:
    return f"user:{user_id}:{action}"


def _raise_limit_error() -> None:
    raise HTTPException(
        status_code=429,
        detail="Слишком много запросов. Попробуйте позже.",
    )


async def enforce_user_limit(
    user_id: int,
    action: str,
    limit: int,
    window_seconds: int,
    *,
    fail_closed: bool = False,
) -> None:
    """Enforce a shared per-user limit on an async write endpoint."""
    if not await get_rate_limiter().hit(
        _limit_key(user_id, action),
        limit,
        window_seconds,
        fail_closed=fail_closed,
    ):
        _raise_limit_error()


def enforce_user_limit_sync(
    user_id: int,
    action: str,
    limit: int,
    window_seconds: int,
    *,
    fail_closed: bool = False,
) -> None:
    """Enforce a shared per-user limit on a sync write endpoint."""
    if not get_rate_limiter().hit_sync(
        _limit_key(user_id, action),
        limit,
        window_seconds,
        fail_closed=fail_closed,
    ):
        _raise_limit_error()
