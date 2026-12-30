"""Ephemeral live geolocation storage for active trips (Redis TTL + in-memory fallback).

Coordinates are never persisted to PostgreSQL and expire automatically after
``LIVE_LOCATION_TTL_SECONDS`` or immediately when sharing/the trip ends.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import threading
import time
from typing import Any

from rate_limit import get_active_redis_client, get_rate_limiter

logger = logging.getLogger("birge")

LIVE_LOCATION_TTL_SECONDS = 90

_mem_lock = threading.Lock()
_mem_locations: dict[int, dict[int, tuple[float, dict[str, Any]]]] = {}
_LIVE_LOCATION_PURGE_INTERVAL_SECONDS = 30
_mem_last_purge = 0.0
_LIVE_REDIS_COOLDOWN_SECONDS = 5.0
_live_redis_fail_until = 0.0


def _get_live_redis_client() -> Any:
    # Keep live-location Redis cooldown isolated from RateLimiter so blips never 503 auth.
    if time.monotonic() < _live_redis_fail_until:
        return None
    return get_active_redis_client(get_rate_limiter())


def _mark_live_redis_failed(exc: BaseException) -> None:
    global _live_redis_fail_until
    _live_redis_fail_until = time.monotonic() + _LIVE_REDIS_COOLDOWN_SECONDS
    logger.warning(
        "[LiveLocations] Redis unavailable (%s); pausing live-location Redis for %.0fs",
        type(exc).__name__,
        _LIVE_REDIS_COOLDOWN_SECONDS,
    )


def _redis_key(trip_id: int, user_id: int) -> str:
    return f"birge:live:{trip_id}:{user_id}"


def _redis_index_key(trip_id: int) -> str:
    return f"birge:live:users:{trip_id}"


def _purge_expired_locked(now: float) -> int:
    removed = 0
    for trip_id in list(_mem_locations):
        trip_bucket = _mem_locations.get(trip_id)
        if not trip_bucket:
            _mem_locations.pop(trip_id, None)
            continue
        expired_uids = [
            uid for uid, item in trip_bucket.items() if item[0] <= now
        ]
        for uid in expired_uids:
            trip_bucket.pop(uid, None)
            removed += 1
        if not trip_bucket:
            _mem_locations.pop(trip_id, None)
    return removed


def set_live_location(
    trip_id: int,
    user_id: int,
    *,
    name: str | None,
    role: str,
    lat: float,
    lng: float,
    accuracy_m: float | None = None,
) -> dict[str, Any]:
    """Store or refresh one participant's ephemeral live coordinates."""
    global _mem_last_purge
    entry: dict[str, Any] = {
        "user_id": int(user_id),
        "name": name,
        "role": "driver" if role == "driver" else "passenger",
        "lat": round(float(lat), 6),
        "lng": round(float(lng), 6),
        "accuracy_m": round(float(accuracy_m), 1) if accuracy_m is not None else None,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    client = _get_live_redis_client()
    if client is not None:
        try:
            key = _redis_key(trip_id, user_id)
            idx_key = _redis_index_key(trip_id)
            pipe = client.pipeline(transaction=False)
            pipe.setex(key, LIVE_LOCATION_TTL_SECONDS, json.dumps(entry, ensure_ascii=False))
            pipe.sadd(idx_key, str(user_id))
            pipe.expire(idx_key, LIVE_LOCATION_TTL_SECONDS * 2)
            pipe.execute()
            return entry
        except Exception as exc:
            _mark_live_redis_failed(exc)

    now = time.monotonic()
    expires_at = now + LIVE_LOCATION_TTL_SECONDS
    with _mem_lock:
        if now - _mem_last_purge >= _LIVE_LOCATION_PURGE_INTERVAL_SECONDS:
            _purge_expired_locked(now)
            _mem_last_purge = now
        trip_bucket = _mem_locations.setdefault(int(trip_id), {})
        trip_bucket[int(user_id)] = (expires_at, entry)
    return entry


def get_live_locations(trip_id: int) -> list[dict[str, Any]]:
    """Return active, non-expired live coordinates for a trip."""
    client = _get_live_redis_client()
    if client is not None:
        try:
            idx_key = _redis_index_key(trip_id)
            raw_members = client.smembers(idx_key) or set()
            members = sorted(
                m.decode("utf-8") if isinstance(m, bytes) else str(m)
                for m in raw_members
            )
            if not members:
                return []
            valid_pairs: list[tuple[str, str]] = []
            stale: list[str] = []
            for uid_str in members:
                try:
                    valid_pairs.append((uid_str, _redis_key(trip_id, int(uid_str))))
                except (TypeError, ValueError):
                    stale.append(uid_str)
            items: list[dict[str, Any]] = []
            if valid_pairs:
                raw_values = client.mget([key for _, key in valid_pairs])
                for (uid_str, _), raw in zip(valid_pairs, raw_values, strict=True):
                    if not raw:
                        stale.append(uid_str)
                        continue
                    try:
                        decoded = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                        parsed = json.loads(decoded)
                        if isinstance(parsed, dict):
                            items.append(parsed)
                        else:
                            stale.append(uid_str)
                    except (TypeError, ValueError):
                        stale.append(uid_str)
            if stale:
                client.srem(idx_key, *stale)
            return sorted(items, key=lambda r: int(r.get("user_id") or 0))
        except Exception as exc:
            _mark_live_redis_failed(exc)

    now = time.monotonic()
    with _mem_lock:
        trip_bucket = _mem_locations.get(int(trip_id))
        if not trip_bucket:
            return []
        active: list[dict[str, Any]] = []
        expired_uids: list[int] = []
        for uid, (exp, payload) in trip_bucket.items():
            if exp <= now:
                expired_uids.append(uid)
            else:
                active.append(payload)
        for uid in expired_uids:
            trip_bucket.pop(uid, None)
        if not trip_bucket:
            _mem_locations.pop(int(trip_id), None)
        return sorted(active, key=lambda r: int(r.get("user_id") or 0))


def purge_expired_live_locations() -> int:
    """Drop expired in-memory live locations without waiting for a trip read."""
    global _mem_last_purge
    now = time.monotonic()
    with _mem_lock:
        removed = _purge_expired_locked(now)
        _mem_last_purge = now
        return removed


def clear_live_location(trip_id: int, user_id: int) -> None:
    """Immediately stop sharing and drop a participant's live coordinates."""
    client = _get_live_redis_client()
    if client is not None:
        try:
            pipe = client.pipeline(transaction=False)
            pipe.delete(_redis_key(trip_id, user_id))
            pipe.srem(_redis_index_key(trip_id), str(user_id))
            pipe.execute()
        except Exception as exc:
            _mark_live_redis_failed(exc)

    with _mem_lock:
        trip_bucket = _mem_locations.get(int(trip_id))
        if trip_bucket:
            trip_bucket.pop(int(user_id), None)
            if not trip_bucket:
                _mem_locations.pop(int(trip_id), None)


def clear_trip_locations(trip_id: int) -> None:
    """Clear every participant's ephemeral location when a trip finishes or cancels."""
    client = _get_live_redis_client()
    if client is not None:
        try:
            idx_key = _redis_index_key(trip_id)
            members = client.smembers(idx_key) or set()
            keys = [idx_key]
            for raw_uid in members:
                uid_str = raw_uid.decode("utf-8") if isinstance(raw_uid, bytes) else str(raw_uid)
                try:
                    keys.append(_redis_key(trip_id, int(uid_str)))
                except (TypeError, ValueError):
                    continue
            if keys:
                client.delete(*keys)
        except Exception as exc:
            _mark_live_redis_failed(exc)

    with _mem_lock:
        _mem_locations.pop(int(trip_id), None)


def reset_live_locations() -> None:
    """Clear in-memory live locations and Redis cooldown (used by tests)."""
    global _mem_last_purge, _live_redis_fail_until
    _live_redis_fail_until = 0.0
    with _mem_lock:
        _mem_locations.clear()
        _mem_last_purge = 0.0
