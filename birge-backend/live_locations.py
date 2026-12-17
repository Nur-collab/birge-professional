"""Ephemeral live geolocation storage for active trips (Redis TTL + in-memory fallback).

Coordinates are never persisted to PostgreSQL and expire automatically after
``LIVE_LOCATION_TTL_SECONDS`` or immediately when sharing/the trip ends.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import threading
import time
from typing import Any

from rate_limit import get_active_redis_client, get_rate_limiter, mark_limiter_redis_failed

LIVE_LOCATION_TTL_SECONDS = 90

_mem_lock = threading.Lock()
_mem_locations: dict[int, dict[int, tuple[float, dict[str, Any]]]] = {}
_LIVE_LOCATION_PURGE_INTERVAL_SECONDS = 30
_mem_last_purge = 0.0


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

    limiter = get_rate_limiter()
    client = get_active_redis_client(limiter)
    if client is not None:
        try:
            key = _redis_key(trip_id, user_id)
            idx_key = _redis_index_key(trip_id)
            client.setex(key, LIVE_LOCATION_TTL_SECONDS, json.dumps(entry, ensure_ascii=False))
            client.sadd(idx_key, str(user_id))
            client.expire(idx_key, LIVE_LOCATION_TTL_SECONDS * 2)
            return entry
        except Exception as exc:
            mark_limiter_redis_failed(limiter, exc, "LiveLocations")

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
    limiter = get_rate_limiter()
    client = get_active_redis_client(limiter)
    if client is not None:
        try:
            idx_key = _redis_index_key(trip_id)
            members = sorted(
                (m.decode("utf-8") if isinstance(m, bytes) else str(m))
                for m in (client.smembers(idx_key) or set())
            )
            if not members:
                return []
            keys = [_redis_key(trip_id, int(uid_str)) for uid_str in members]
            raw_values = client.mget(keys)
            items: list[dict[str, Any]] = []
            stale: list[str] = []
            for uid_str, raw in zip(members, raw_values, strict=True):
                if not raw:
                    stale.append(uid_str)
                    continue
                decoded = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                parsed = json.loads(decoded)
                if isinstance(parsed, dict):
                    items.append(parsed)
            if stale:
                client.srem(idx_key, *stale)
            return sorted(items, key=lambda r: int(r.get("user_id") or 0))
        except Exception as exc:
            mark_limiter_redis_failed(limiter, exc, "LiveLocations")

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
    limiter = get_rate_limiter()
    client = get_active_redis_client(limiter)
    if client is not None:
        try:
            client.delete(_redis_key(trip_id, user_id))
            client.srem(_redis_index_key(trip_id), str(user_id))
        except Exception as exc:
            mark_limiter_redis_failed(limiter, exc, "LiveLocations")

    with _mem_lock:
        trip_bucket = _mem_locations.get(int(trip_id))
        if trip_bucket:
            trip_bucket.pop(int(user_id), None)
            if not trip_bucket:
                _mem_locations.pop(int(trip_id), None)


def clear_trip_locations(trip_id: int) -> None:
    """Clear every participant's ephemeral location when a trip finishes or cancels."""
    limiter = get_rate_limiter()
    client = get_active_redis_client(limiter)
    if client is not None:
        try:
            idx_key = _redis_index_key(trip_id)
            members = client.smembers(idx_key) or set()
            keys = [idx_key]
            for raw_uid in members:
                uid_str = raw_uid.decode("utf-8") if isinstance(raw_uid, bytes) else str(raw_uid)
                keys.append(_redis_key(trip_id, int(uid_str)))
            if keys:
                client.delete(*keys)
        except Exception as exc:
            mark_limiter_redis_failed(limiter, exc, "LiveLocations")

    with _mem_lock:
        _mem_locations.pop(int(trip_id), None)


def reset_live_locations() -> None:
    """Clear in-memory live locations (used by tests)."""
    global _mem_last_purge
    with _mem_lock:
        _mem_locations.clear()
        _mem_last_purge = 0.0
