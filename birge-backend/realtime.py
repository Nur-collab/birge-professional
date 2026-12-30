"""Realtime fan-out for WebSocket chat and SSE.

Every worker keeps its own local WebSocket connections and SSE queues. When
REDIS_URL is configured, events are published to one Redis channel and every
worker dispatches them to its local clients. Without Redis the module keeps
the original in-process behavior for local development and tests.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import redis
from fastapi import WebSocket
from sqlalchemy.orm import Session

import models

logger = logging.getLogger("birge")

CHANNEL = "birge:realtime"


MAX_WS_CONNECTIONS_PER_TRIP = 100
MAX_WS_CONNECTIONS_PER_USER = 5
WS_CONNECTION_LEASE_SECONDS = 60

# Acquire both counters atomically. If either cap is exhausted, undo both
# increments; otherwise ensure both keys have a TTL so a dead worker cannot
# hold slots forever. The lease is refreshed by the connection heartbeat.
_WS_ACQUIRE_LUA = """
local trip_count = redis.call('INCR', KEYS[1])
local user_count = redis.call('INCR', KEYS[2])
local trip_limit = tonumber(ARGV[1])
local user_limit = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
if trip_count > trip_limit or user_count > user_limit then
  local trip_after = redis.call('DECR', KEYS[1])
  local user_after = redis.call('DECR', KEYS[2])
  if tonumber(trip_after) <= 0 then
    redis.call('DEL', KEYS[1])
  end
  if tonumber(user_after) <= 0 then
    redis.call('DEL', KEYS[2])
  end
  return 0
end
redis.call('EXPIRE', KEYS[1], ttl)
redis.call('EXPIRE', KEYS[2], ttl)
return 1
"""


_WS_RELEASE_LUA = """
-- birge:ws:release
local trip_after = redis.call('DECR', KEYS[1])
if tonumber(trip_after) <= 0 then
  redis.call('DEL', KEYS[1])
end
local user_after = redis.call('DECR', KEYS[2])
if tonumber(user_after) <= 0 then
  redis.call('DEL', KEYS[2])
end
return 1
"""

_SSE_ACQUIRE_LUA = """
-- birge:sse:acquire
local count = redis.call('INCR', KEYS[1])
if count > tonumber(ARGV[1]) then
  local after = redis.call('DECR', KEYS[1])
  if tonumber(after) <= 0 then
    redis.call('DEL', KEYS[1])
  end
  return 0
end
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]))
return 1
"""

_SSE_RELEASE_LUA = """
-- birge:sse:release
local after = redis.call('DECR', KEYS[1])
if tonumber(after) <= 0 then
  redis.call('DEL', KEYS[1])
end
return 1
"""


class WSConnectionLimiter:
    """Cap chat sockets per trip/user across workers via Redis counters.

    Without ``REDIS_URL`` the same checks use process-local counters. That
    fallback is intentional for local development; production should run with
    Redis so all workers share the cap. If Redis was configured but the acquire
    command fails, the connection is rejected rather than mixed with a local
    counter that would be released against the wrong backend.
    """

    _KEY_PREFIX = "birge:ws:connections"

    def __init__(
        self,
        max_per_trip: int = MAX_WS_CONNECTIONS_PER_TRIP,
        max_per_user: int = MAX_WS_CONNECTIONS_PER_USER,
        redis_client: Optional[redis.Redis] = None,
        lease_seconds: int = WS_CONNECTION_LEASE_SECONDS,
    ) -> None:
        self._max_per_trip = max(1, int(max_per_trip))
        self._max_per_user = max(1, int(max_per_user))
        self._redis_client = redis_client
        self._lease_seconds = max(1, int(lease_seconds))
        self._trip_counts: dict[str, int] = {}
        self._user_counts: dict[tuple[str, int], int] = {}
        self._lock = threading.Lock()

    def _client(self) -> Optional[redis.Redis]:
        if self._redis_client is not None:
            return self._redis_client
        return _publish_client

    @property
    def is_distributed(self) -> bool:
        return self._client() is not None

    def _keys(self, trip_id: str, user_id: int) -> tuple[str, str]:
        return (
            f"{self._KEY_PREFIX}:trip:{trip_id}",
            f"{self._KEY_PREFIX}:user:{trip_id}:{user_id}",
        )

    def try_acquire(self, trip_id: str, user_id: int) -> bool:
        client = self._client()
        if client is not None:
            if self._redis_client is None and time.monotonic() < _realtime_fail_until:
                return False
            trip_key, user_key = self._keys(trip_id, user_id)
            try:
                return bool(int(client.eval(
                    _WS_ACQUIRE_LUA,
                    2,
                    trip_key,
                    user_key,
                    self._max_per_trip,
                    self._max_per_user,
                    self._lease_seconds,
                )))
            except Exception as exc:
                # Do not fall through to local counters after a Redis attempt:
                # the eventual release would target the wrong backend and could
                # decrement another worker's slots.
                if self._redis_client is None:
                    _mark_realtime_redis_failed(exc)
                logger.exception("[WS] Redis connection cap unavailable; rejecting connection")
                return False

        with self._lock:
            if (
                self._trip_counts.get(trip_id, 0) >= self._max_per_trip
                or self._user_counts.get((trip_id, user_id), 0) >= self._max_per_user
            ):
                return False
            self._trip_counts[trip_id] = self._trip_counts.get(trip_id, 0) + 1
            self._user_counts[(trip_id, user_id)] = self._user_counts.get(
                (trip_id, user_id), 0
            ) + 1
            return True

    def refresh(self, trip_id: str, user_id: int) -> None:
        client = self._client()
        if client is None:
            return
        if self._redis_client is None and time.monotonic() < _realtime_fail_until:
            return
        trip_key, user_key = self._keys(trip_id, user_id)
        try:
            client.expire(trip_key, self._lease_seconds)
            client.expire(user_key, self._lease_seconds)
        except Exception as exc:
            if self._redis_client is None:
                _mark_realtime_redis_failed(exc)
            logger.warning("[WS] Redis connection lease refresh failed: %s", type(exc).__name__)

    def release(self, trip_id: str, user_id: int) -> None:
        client = self._client()
        if client is not None:
            trip_key, user_key = self._keys(trip_id, user_id)
            last_exc: Optional[Exception] = None
            for attempt in range(2):
                try:
                    client.eval(_WS_RELEASE_LUA, 2, trip_key, user_key)
                    return
                except Exception as exc:
                    last_exc = exc
                    if attempt == 0:
                        time.sleep(0.05)
            if self._redis_client is None and last_exc is not None:
                _mark_realtime_redis_failed(last_exc)
            logger.warning(
                "[WS] Redis connection cap release failed: %s",
                type(last_exc).__name__ if last_exc else "unknown",
            )
            return

        with self._lock:
            trip_count = self._trip_counts.get(trip_id, 0) - 1
            if trip_count > 0:
                self._trip_counts[trip_id] = trip_count
            else:
                self._trip_counts.pop(trip_id, None)
            user_key = (trip_id, user_id)
            user_count = self._user_counts.get(user_key, 0) - 1
            if user_count > 0:
                self._user_counts[user_key] = user_count
            else:
                self._user_counts.pop(user_key, None)

    def active_counts(self, trip_id: str, user_id: int) -> tuple[int, int]:
        client = self._client()
        if client is not None:
            try:
                trip_key, user_key = self._keys(trip_id, user_id)
                return max(0, int(client.get(trip_key) or 0)), max(
                    0, int(client.get(user_key) or 0)
                )
            except Exception:
                pass
        with self._lock:
            return (
                self._trip_counts.get(trip_id, 0),
                self._user_counts.get((trip_id, user_id), 0),
            )


ws_connection_limiter = WSConnectionLimiter()


class ConnectionManager:
    def __init__(self, limiter: Optional[WSConnectionLimiter] = None):
        self.active_connections: Dict[str, List[WebSocket]] = {}
        self._socket_users: Dict[WebSocket, int] = {}
        self._socket_trips: Dict[WebSocket, str] = {}
        self._limiter = limiter or WSConnectionLimiter()

    async def _acquire(self, trip_id: str, user_id: int) -> bool:
        if self._limiter.is_distributed:
            return await asyncio.to_thread(self._limiter.try_acquire, trip_id, user_id)
        return self._limiter.try_acquire(trip_id, user_id)

    async def _release(self, trip_id: str, user_id: int) -> None:
        if self._limiter.is_distributed:
            await asyncio.to_thread(self._limiter.release, trip_id, user_id)
        else:
            self._limiter.release(trip_id, user_id)

    async def connect(self, websocket: WebSocket, trip_id: str, user_id: int) -> bool:
        if not await self._acquire(trip_id, user_id):
            await websocket.close(code=1013, reason="Too many chat connections")
            return False
        try:
            await websocket.accept()
        except BaseException:
            await self._release(trip_id, user_id)
            raise
        self.active_connections.setdefault(trip_id, []).append(websocket)
        self._socket_users[websocket] = user_id
        self._socket_trips[websocket] = trip_id
        return True

    async def disconnect(self, websocket: WebSocket, trip_id: str) -> None:
        if trip_id in self.active_connections:
            if websocket in self.active_connections[trip_id]:
                self.active_connections[trip_id].remove(websocket)
            if not self.active_connections[trip_id]:
                self.active_connections.pop(trip_id)
        self._socket_trips.pop(websocket, None)
        user_id = self._socket_users.pop(websocket, None)
        if user_id is not None:
            await self._release(trip_id, user_id)

    async def refresh(self, websocket: WebSocket) -> None:
        """Extend this socket's Redis lease while it is still alive."""
        user_id = self._socket_users.get(websocket)
        trip_id = self._socket_trips.get(websocket)
        if user_id is None or trip_id is None or not self._limiter.is_distributed:
            return
        await asyncio.to_thread(self._limiter.refresh, trip_id, user_id)

    async def broadcast(self, message: str, trip_id: str):
        connections = list(self.active_connections.get(trip_id) or ())
        if not connections:
            return

        async def _send_one(connection: WebSocket) -> Optional[WebSocket]:
            try:
                await asyncio.wait_for(connection.send_text(message), timeout=5.0)
                return None
            except Exception as exc:
                logger.warning(f"[WS] Error broadcasting to client on trip {trip_id}: {exc}")
                return connection

        results = await asyncio.gather(*(_send_one(conn) for conn in connections))
        for dead in results:
            if dead is not None:
                await self.disconnect(dead, trip_id)


manager = ConnectionManager()


class SSEManager:
    """Хранит список asyncio.Queue для каждого user_id.

    Поддерживает несколько одновременных подключений одного пользователя
    (например, две открытые вкладки браузера) — все получают события.
    """

    def __init__(self):
        self._queues: dict[int, list[asyncio.Queue]] = {}

    def subscribe(self, user_id: int) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=50)
        if user_id not in self._queues:
            self._queues[user_id] = []
        self._queues[user_id].append(q)
        return q

    def unsubscribe(self, user_id: int, q: asyncio.Queue) -> None:
        queues = self._queues.get(user_id)
        if queues and q in queues:
            queues.remove(q)
        if not queues:
            self._queues.pop(user_id, None)

    async def push(self, user_id: int, data: str) -> None:
        """Отправляет событие во все активные очереди пользователя (non-blocking)."""
        for q in list(self._queues.get(user_id, [])):
            try:
                q.put_nowait(data)
            except asyncio.QueueFull:
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
                with contextlib.suppress(asyncio.QueueFull):
                    q.put_nowait(data)


MAX_SSE_STREAMS_PER_USER = 2


class SSEStreamLimiter:
    """Cap simultaneous SSE streams per user across processes via Redis when configured.

    Falls back to process-local memory when REDIS_URL is empty or unavailable.
    """

    _KEY_PREFIX = "birge:sse:streams"
    _TTL_SECONDS = 180

    def __init__(
        self,
        max_per_user: int = MAX_SSE_STREAMS_PER_USER,
        redis_client: Optional[redis.Redis] = None,
    ) -> None:
        self._max_per_user = max(1, int(max_per_user))
        self._redis_client = redis_client
        self._active: dict[int, int] = {}
        self._lock = threading.Lock()

    @property
    def max_per_user(self) -> int:
        return self._max_per_user

    def _client(self) -> Optional[redis.Redis]:
        if self._redis_client is not None:
            return self._redis_client
        return _publish_client

    @property
    def is_distributed(self) -> bool:
        return self._client() is not None

    def _key(self, user_id: int) -> str:
        return f"{self._KEY_PREFIX}:{user_id}"

    def try_acquire(self, user_id: int) -> bool:
        client = self._client()
        if client is not None:
            if self._redis_client is None and time.monotonic() < _realtime_fail_until:
                return False
            key = self._key(user_id)
            try:
                return bool(int(client.eval(
                    _SSE_ACQUIRE_LUA,
                    1,
                    key,
                    self._max_per_user,
                    self._TTL_SECONDS,
                )))
            except Exception as exc:
                # Fail closed when Redis is configured so acquire and release never
                # drift between Redis and process-local memory.
                if self._redis_client is None:
                    _mark_realtime_redis_failed(exc)
                logger.exception("[SSE] Redis limiter unavailable; rejecting stream")
                return False

        with self._lock:
            current = self._active.get(user_id, 0)
            if current >= self._max_per_user:
                return False
            self._active[user_id] = current + 1
            return True

    def refresh(self, user_id: int) -> None:
        client = self._client()
        if client is not None:
            if self._redis_client is None and time.monotonic() < _realtime_fail_until:
                return
            try:
                client.expire(self._key(user_id), self._TTL_SECONDS)
            except Exception as exc:
                if self._redis_client is None:
                    _mark_realtime_redis_failed(exc)

    def release(self, user_id: int) -> None:
        client = self._client()
        if client is not None:
            key = self._key(user_id)
            last_exc: Optional[Exception] = None
            for attempt in range(2):
                try:
                    client.eval(_SSE_RELEASE_LUA, 1, key)
                    return
                except Exception as exc:
                    last_exc = exc
                    if attempt == 0:
                        time.sleep(0.05)
            if self._redis_client is None and last_exc is not None:
                _mark_realtime_redis_failed(last_exc)
            logger.warning(
                "[SSE] Redis limiter release failed: %s",
                type(last_exc).__name__ if last_exc else "unknown",
            )
            return

        with self._lock:
            current = self._active.get(user_id, 0)
            if current <= 1:
                self._active.pop(user_id, None)
            else:
                self._active[user_id] = current - 1

    def active_count(self, user_id: int) -> int:
        client = self._client()
        if client is not None:
            try:
                raw = client.get(self._key(user_id))
                return max(0, int(raw or 0))
            except Exception:
                pass

        with self._lock:
            return self._active.get(user_id, 0)


sse_manager = SSEManager()        # passenger: receives accept/decline events
driver_sse_manager = SSEManager()  # driver: receives new trip-request events
sse_stream_limiter = SSEStreamLimiter()

_redis_url: str = ""
_publish_client: Optional[redis.Redis] = None
_listener_thread: Optional[threading.Thread] = None
_stop_event: Optional[threading.Event] = None
_ready: Optional[asyncio.Event] = None
_loop: Optional[asyncio.AbstractEventLoop] = None


async def _dispatch_local(event: dict[str, Any]) -> None:
    if not isinstance(event, dict):
        return
    kind = event.get("kind")
    data = event.get("data")
    if not isinstance(data, str):
        return
    try:
        if kind == "sse_driver":
            await driver_sse_manager.push(int(event["user_id"]), data)
        elif kind == "sse_requester":
            await sse_manager.push(int(event["user_id"]), data)
        elif kind == "ws_chat":
            await manager.broadcast(data, str(event["trip_id"]))
        else:
            logger.warning("[Realtime] Unknown event kind: %r", kind)
    except (KeyError, TypeError, ValueError):
        logger.warning("[Realtime] Invalid event payload: %r", event)


def _listen_loop(
    redis_url: str,
    loop: asyncio.AbstractEventLoop,
    ready: asyncio.Event,
    stop: threading.Event,
) -> None:
    delay = 1.0
    while not stop.is_set() and not loop.is_closed():
        client = None
        pubsub = None
        try:
            client = redis.Redis.from_url(
                redis_url,
                decode_responses=True,
                protocol=2,
                socket_connect_timeout=3,
                socket_timeout=3,
            )
            pubsub = client.pubsub()
            pubsub.subscribe(CHANNEL)
            loop.call_soon_threadsafe(ready.set)
            delay = 1.0

            while not stop.is_set():
                message = pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                if not message or message.get("type") != "message":
                    continue
                try:
                    event = json.loads(message["data"])
                except (TypeError, ValueError):
                    logger.warning("[Realtime] Invalid Pub/Sub payload")
                    continue
                try:
                    asyncio.run_coroutine_threadsafe(_dispatch_local(event), loop)
                except RuntimeError:
                    return
        except Exception:
            if stop.is_set() or loop.is_closed():
                break
            logger.exception(
                "[Realtime] Redis Pub/Sub listener failed; reconnecting in %.1fs",
                delay,
            )
            stop.wait(delay)
            delay = min(delay * 2, 30.0)
        finally:
            if pubsub is not None:
                with contextlib.suppress(Exception):
                    pubsub.close()
            if client is not None:
                with contextlib.suppress(Exception):
                    client.close()


def _redact_redis_target(url: str) -> str:
    """Return scheme://host:port without exposing Redis credentials in logs."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid-redis-url>"
    scheme = parts.scheme or "redis"
    host = parts.hostname or "<unknown>"
    if parts.port is not None:
        return f"{scheme}://{host}:{parts.port}"
    return f"{scheme}://{host}"


async def start_realtime(
    redis_url: Optional[str] = None,
    *,
    subscribe: bool = True,
) -> None:
    """Start Redis realtime client. Set ``subscribe=False`` for publish-only workers."""
    global _redis_url, _publish_client, _listener_thread, _stop_event, _ready, _loop

    target = (redis_url if redis_url is not None else os.environ.get("REDIS_URL", "")).strip()
    if not target:
        logger.info("[Realtime] REDIS_URL is empty; using in-process delivery")
        return
    safe_target = _redact_redis_target(target)

    if _publish_client is not None and _redis_url == target:
        listener_alive = _listener_thread is not None and _listener_thread.is_alive()
        if (subscribe and listener_alive) or (not subscribe and not listener_alive):
            return
    if _publish_client is not None or (_listener_thread is not None and _listener_thread.is_alive()):
        await stop_realtime()

    loop = asyncio.get_running_loop()
    client = redis.Redis.from_url(
        target,
        decode_responses=True,
        protocol=2,
        socket_connect_timeout=3,
        socket_timeout=3,
        max_connections=8,
    )
    try:
        await asyncio.to_thread(client.ping)
    except Exception:
        client.close()
        logger.exception("[Realtime] Cannot connect to Redis at %s", safe_target)
        raise

    if not subscribe:
        _redis_url = target
        _publish_client = client
        _listener_thread = None
        _stop_event = None
        _ready = None
        _loop = loop
        logger.info("[Realtime] Redis publish-only client started: %s", safe_target)
        return

    ready = asyncio.Event()
    stop = threading.Event()
    thread = threading.Thread(
        target=_listen_loop,
        args=(target, loop, ready, stop),
        name="birge-realtime",
        daemon=True,
    )
    _redis_url = target
    _publish_client = client
    _listener_thread = thread
    _stop_event = stop
    _ready = ready
    _loop = loop
    thread.start()
    try:
        await asyncio.wait_for(ready.wait(), timeout=5)
    except asyncio.TimeoutError as exc:
        await stop_realtime()
        raise RuntimeError("Realtime Redis listener did not become ready") from exc
    logger.info("[Realtime] Redis Pub/Sub listener started: %s", safe_target)


async def wait_ready(timeout: float = 5) -> None:
    """Wait until the current Redis subscription is active."""
    if _ready is None:
        return
    await asyncio.wait_for(_ready.wait(), timeout)


async def stop_realtime() -> None:
    global _redis_url, _publish_client, _listener_thread, _stop_event, _ready, _loop

    stop = _stop_event
    thread = _listener_thread
    client = _publish_client
    _redis_url = ""
    _publish_client = None
    _listener_thread = None
    _stop_event = None
    _ready = None
    _loop = None

    if stop is not None:
        stop.set()
    if thread is not None:
        await asyncio.to_thread(thread.join, 3)
    if client is not None:
        await asyncio.to_thread(client.close)


_REALTIME_FAILURE_COOLDOWN_SECONDS = 5.0
_realtime_fail_until = 0.0


def _mark_realtime_redis_failed(exc: BaseException) -> None:
    global _realtime_fail_until
    _realtime_fail_until = time.monotonic() + _REALTIME_FAILURE_COOLDOWN_SECONDS
    logger.warning(
        "[Realtime] Redis unavailable (%s); falling back locally for %.0fs",
        type(exc).__name__,
        _REALTIME_FAILURE_COOLDOWN_SECONDS,
    )


async def _publish(event: dict[str, Any]) -> bool:
    client = _publish_client
    if client is None or time.monotonic() < _realtime_fail_until:
        return False
    payload = json.dumps(event, ensure_ascii=False)
    try:
        await asyncio.to_thread(client.publish, CHANNEL, payload)
        return True
    except Exception as exc:
        _mark_realtime_redis_failed(exc)
        return False


async def publish_driver_event(user_id: int, data: str) -> None:
    if await _publish({"kind": "sse_driver", "user_id": user_id, "data": data}):
        return
    await driver_sse_manager.push(user_id, data)


async def publish_requester_event(user_id: int, data: str) -> None:
    if await _publish({"kind": "sse_requester", "user_id": user_id, "data": data}):
        return
    await sse_manager.push(user_id, data)


async def publish_chat_message(trip_id: str | int, data: str) -> None:
    if await _publish({"kind": "ws_chat", "trip_id": str(trip_id), "data": data}):
        return
    await manager.broadcast(data, str(trip_id))


def is_trip_participant(db: Session, trip_id: int, user_id: int, *, active_only: bool = False) -> bool:
    """Проверяет, имеет ли пользователь право доступа к чату/данным поездки."""
    trip = db.query(models.Trip).filter(models.Trip.id == trip_id).first()
    if not trip:
        return False
    if trip.user_id == user_id:
        return True

    allowed_statuses = ["accepted"] if active_only else ["accepted", "completed"]
    accepted_as_passenger = db.query(models.TripRequest).filter(
        models.TripRequest.trip_id == trip_id,
        models.TripRequest.requester_id == user_id,
        models.TripRequest.status.in_(allowed_statuses),
    ).first()
    if accepted_as_passenger:
        return True

    accepted_as_driver = db.query(models.TripRequest).filter(
        models.TripRequest.requester_trip_id == trip_id,
        models.TripRequest.driver_id == user_id,
        models.TripRequest.status.in_(allowed_statuses),
    ).first()
    return bool(accepted_as_driver)
