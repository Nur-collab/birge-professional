"""Geolocation constants, offline Bishkek/Chuy hubs, TTL geocache, corridor matching, and routing."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import threading
import time
from typing import Any, Optional
import weakref

import httpx

from places import PLACES, Place, find_place, suggest_places
from rate_limit import get_active_redis_client, get_rate_limiter

logger = logging.getLogger("birge")

BISHKEK_CENTER: tuple[float, float] = (42.8761, 74.6037)
DEFAULT_CORRIDOR_KM = 2.0
MIN_ADAPTIVE_CORRIDOR_KM = 0.55
ADAPTIVE_CORRIDOR_RATIO = 0.35
URBAN_ROAD_FACTOR = 1.35
URBAN_SPEED_KMH = 26.0
GEO_HTTP_TIMEOUT = 2.5
GEO_CACHE_TTL_SECONDS = 86400
GEO_MISS_CACHE_TTL_SECONDS = 300
GEO_FALLBACK_CACHE_TTL_SECONDS = 120
ROUTE_CACHE_TTL_SECONDS = 3600
ROUTE_FALLBACK_CACHE_TTL_SECONDS = 60
_NOMINATIM_MIN_INTERVAL_SECONDS = 1.1
_GEO_USER_AGENT = "BirgeCarpool/1.0 (+https://birge-professional.vercel.app; support@birge.kg)"
_geo_http_clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = (
    weakref.WeakKeyDictionary()
)


_DEFAULT_OSRM_BASE_URL = "https://router.project-osrm.org"
_DEFAULT_PHOTON_BASE_URL = "https://photon.komoot.io"
_DEFAULT_NOMINATIM_BASE_URL = "https://nominatim.openstreetmap.org"
_GEO_429_DEFAULT_BACKOFF_SECONDS = 30.0
_GEO_429_MAX_BACKOFF_SECONDS = 300.0
_provider_backoff_until: dict[str, float] = {}
_inflight_geo: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Task[Any]]] = (
    weakref.WeakKeyDictionary()
)


def _osrm_base_url() -> str:
    return (os.environ.get("OSRM_BASE_URL", "").strip() or _DEFAULT_OSRM_BASE_URL).rstrip("/")


def _photon_base_url() -> str:
    return (os.environ.get("PHOTON_BASE_URL", "").strip() or _DEFAULT_PHOTON_BASE_URL).rstrip("/")


def _nominatim_base_url() -> str:
    return (
        os.environ.get("NOMINATIM_BASE_URL", "").strip() or _DEFAULT_NOMINATIM_BASE_URL
    ).rstrip("/")


def _should_pace_nominatim() -> bool:
    if os.environ.get("GEO_DISABLE_NOMINATIM_PACE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return False
    return "nominatim.openstreetmap.org" in _nominatim_base_url().lower()


def _provider_in_backoff(provider: str) -> bool:
    return time.monotonic() < _provider_backoff_until.get(provider, 0.0)


def _record_geo_429(provider: str, resp: httpx.Response) -> None:
    raw = resp.headers.get("Retry-After")
    delay = _GEO_429_DEFAULT_BACKOFF_SECONDS
    if raw is not None:
        try:
            delay = max(1.0, min(_GEO_429_MAX_BACKOFF_SECONDS, float(raw.strip())))
        except ValueError:
            pass
    _provider_backoff_until[provider] = time.monotonic() + delay
    logger.warning("[Geo] Provider %s returned 429; backing off for %.0fs", provider, delay)


async def _singleflight(key: str, coro_factory):
    """Coalesce concurrent identical external geo lookups on the current event loop."""
    loop = asyncio.get_running_loop()
    inflight = _inflight_geo.get(loop)
    if inflight is None:
        inflight = {}
        _inflight_geo[loop] = inflight
    existing = inflight.get(key)
    if existing is not None:
        return await asyncio.shield(existing)
    task = asyncio.create_task(coro_factory())
    inflight[key] = task

    def _clear(done: asyncio.Task[Any]) -> None:
        inflight.pop(key, None)
        # An abandoned task must not log "exception was never retrieved".
        if not done.cancelled():
            done.exception()

    task.add_done_callback(_clear)
    return await asyncio.shield(task)


def _get_geo_http_client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _geo_http_clients.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=GEO_HTTP_TIMEOUT,
            headers={"User-Agent": _GEO_USER_AGENT},
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        _geo_http_clients[loop] = client
    return client


async def close_geo_clients() -> None:
    """Close shared geo HTTP clients bound to the current event loop."""
    loop = asyncio.get_running_loop()
    client = _geo_http_clients.pop(loop, None)
    if client is not None and not client.is_closed:
        await client.aclose()


def _downsample_geometry(raw_coords: list[Any], max_points: int = 100) -> list[list[float]]:
    if len(raw_coords) <= max_points:
        chosen = raw_coords
    else:
        step = (len(raw_coords) - 1) / (max_points - 1)
        chosen = [raw_coords[round(i * step)] for i in range(max_points)]
    return [[round(float(pt[1]), 6), round(float(pt[0]), 6)] for pt in chosen]
_nominatim_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)
_nominatim_last_call = 0.0


async def _pace_nominatim() -> None:
    """Enforce >=1.1s spacing between public Nominatim requests (usage policy)."""
    if not _should_pace_nominatim():
        return
    global _nominatim_last_call
    loop = asyncio.get_running_loop()
    lock = _nominatim_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _nominatim_locks[loop] = lock
    async with lock:
        wait_s = _NOMINATIM_MIN_INTERVAL_SECONDS - (time.monotonic() - _nominatim_last_call)
        if wait_s > 0:
            await asyncio.sleep(wait_s)
        _nominatim_last_call = time.monotonic()

# Backwards-compatible tuple view derived from the single source in places.py.
BISHKEK_HUB_CATALOG: list[tuple[str, tuple[float, float], tuple[str, ...]]] = [
    (place.name, (place.lat, place.lng), place.aliases) for place in PLACES
]

_MEM_CACHE_MAX = 512
_mem_cache: dict[str, tuple[float, Any]] = {}
_mem_cache_lock = threading.Lock()
_GEO_REDIS_COOLDOWN_SECONDS = 5.0
_geo_redis_fail_until = 0.0


def _get_geo_redis_client() -> Optional[Any]:
    # Isolate geo cache failures from RateLimiter so cache blips never trigger 503 on auth.
    if time.monotonic() < _geo_redis_fail_until:
        return None
    return get_active_redis_client(get_rate_limiter())


def _mark_geo_redis_failed(exc: BaseException) -> None:
    global _geo_redis_fail_until
    _geo_redis_fail_until = time.monotonic() + _GEO_REDIS_COOLDOWN_SECONDS
    logger.warning(
        "[GeoCache] Redis unavailable (%s); pausing geo Redis cache for %.0fs",
        type(exc).__name__,
        _GEO_REDIS_COOLDOWN_SECONDS,
    )


def _cache_get(key: str) -> Optional[Any]:
    client = _get_geo_redis_client()
    if client is not None:
        try:
            raw = client.get(key)
        except Exception as exc:
            _mark_geo_redis_failed(exc)
        else:
            if raw:
                try:
                    return json.loads(raw)
                except (TypeError, ValueError):
                    logger.warning("[GeoCache] Ignoring malformed cache entry for key=%s", key)
                    return None

    now = time.monotonic()
    with _mem_cache_lock:
        entry = _mem_cache.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at < now:
            _mem_cache.pop(key, None)
            return None
        return value


def _cache_set(key: str, value: Any, ttl_seconds: int) -> None:
    client = _get_geo_redis_client()
    if client is not None:
        try:
            client.setex(key, ttl_seconds, json.dumps(value, ensure_ascii=False))
            return
        except Exception as exc:
            _mark_geo_redis_failed(exc)

    now = time.monotonic()
    with _mem_cache_lock:
        if len(_mem_cache) >= _MEM_CACHE_MAX:
            expired = [k for k, (exp, _) in _mem_cache.items() if exp < now]
            for k in expired:
                _mem_cache.pop(k, None)
            while len(_mem_cache) >= _MEM_CACHE_MAX:
                _mem_cache.pop(next(iter(_mem_cache)))
        _mem_cache[key] = (now + ttl_seconds, value)


def _cache_set_many(entries: list[tuple[str, Any, int]]) -> None:
    if not entries:
        return
    client = _get_geo_redis_client()
    if client is not None:
        try:
            pipe = client.pipeline(transaction=False)
            for key, value, ttl_seconds in entries:
                pipe.setex(key, ttl_seconds, json.dumps(value, ensure_ascii=False))
            pipe.execute()
            return
        except Exception as exc:
            _mark_geo_redis_failed(exc)
    for key, value, ttl_seconds in entries:
        _cache_set(key, value, ttl_seconds)


def reset_geo_cache() -> None:
    """Clear in-memory geo cache, Redis cooldown, 429 backoff, and singleflight map (tests)."""
    global _geo_redis_fail_until
    _geo_redis_fail_until = 0.0
    _provider_backoff_until.clear()
    _inflight_geo.clear()
    with _mem_cache_lock:
        _mem_cache.clear()


def _norm_text(value: str) -> str:
    return " ".join((value or "").lower().strip().split())


def geocode_bishkek(location_str: str) -> Optional[tuple[float, float]]:
    """Resolve a known Bishkek/Chuy place or landmark string to (lat, lng)."""
    place = find_place(location_str)
    return (place.lat, place.lng) if place else None


def suggest_local_hubs(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Return matching offline Bishkek/Chuy places for instant autocomplete."""
    return [
        {"label": place.name, "lat": place.lat, "lng": place.lng, "source": "hub_cache"}
        for place in suggest_places(query, limit=limit)
    ]


def haversine_km(coord1: tuple[float, float], coord2: tuple[float, float]) -> float:
    """Great-circle distance between two (lat, lng) points in kilometers."""
    lat1, lon1 = math.radians(coord1[0]), math.radians(coord1[1])
    lat2, lon2 = math.radians(coord2[0]), math.radians(coord2[1])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0 * 2.0 * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def _to_local_km(
    coord: tuple[float, float],
    ref: tuple[float, float] = BISHKEK_CENTER,
) -> tuple[float, float]:
    """Project (lat, lng) onto local tangent-plane kilometers around ref."""
    cos_lat = math.cos(math.radians(ref[0]))
    x = (coord[1] - ref[1]) * 111.32 * cos_lat
    y = (coord[0] - ref[0]) * 111.32
    return (x, y)


def point_to_segment_projection(
    point: tuple[float, float],
    seg_start: tuple[float, float],
    seg_end: tuple[float, float],
) -> tuple[float, float]:
    """Return (distance_km, clamped_t in [0, 1]) from point to segment [seg_start, seg_end]."""
    ref = ((seg_start[0] + seg_end[0]) / 2.0, (seg_start[1] + seg_end[1]) / 2.0)
    ax, ay = _to_local_km(seg_start, ref)
    bx, by = _to_local_km(seg_end, ref)
    px, py = _to_local_km(point, ref)

    abx = bx - ax
    aby = by - ay
    len_sq = abx * abx + aby * aby
    if len_sq < 1e-6:
        return haversine_km(point, seg_start), 0.0

    raw_t = ((px - ax) * abx + (py - ay) * aby) / len_sq
    t = max(0.0, min(1.0, raw_t))
    proj_x = ax + t * abx
    proj_y = ay + t * aby
    dist_km = math.hypot(px - proj_x, py - proj_y)
    return dist_km, t


def _polyline_lengths(polyline: list[tuple[float, float]]) -> tuple[list[float], float]:
    cumulative = [0.0]
    total = 0.0
    for a, b in zip(polyline, polyline[1:], strict=False):
        total += haversine_km(a, b)
        cumulative.append(total)
    return cumulative, total


def polyline_point_at(
    polyline: list[tuple[float, float]],
    progress: float,
) -> tuple[float, float]:
    """Return coordinates along a polyline at normalized arc-length progress in [0, 1]."""
    if not polyline:
        return BISHKEK_CENTER
    if len(polyline) == 1:
        return polyline[0]
    clamped = max(0.0, min(1.0, progress))
    cumulative, total = _polyline_lengths(polyline)
    if total <= 1e-6:
        return polyline[0]
    target = clamped * total
    for idx in range(len(polyline) - 1):
        seg_start = cumulative[idx]
        seg_end = cumulative[idx + 1]
        if target <= seg_end or idx == len(polyline) - 2:
            seg_len = seg_end - seg_start
            local_t = 0.0 if seg_len <= 1e-9 else max(0.0, min(1.0, (target - seg_start) / seg_len))
            a, b = polyline[idx], polyline[idx + 1]
            return (a[0] + (b[0] - a[0]) * local_t, a[1] + (b[1] - a[1]) * local_t)
    return polyline[-1]


def point_to_polyline_projection(
    point: tuple[float, float],
    polyline: list[tuple[float, float]],
) -> tuple[float, tuple[float, float], float]:
    """Project point onto a multi-segment route polyline.

    Returns ``(distance_km, closest_point, normalized_arc_t)``.
    """
    if not polyline:
        return 0.0, point, 0.0
    if len(polyline) == 1:
        return haversine_km(point, polyline[0]), polyline[0], 0.0

    cumulative, total = _polyline_lengths(polyline)
    best_dist = float("inf")
    best_point = polyline[0]
    best_progress = 0.0

    for idx, (a, b) in enumerate(zip(polyline, polyline[1:], strict=False)):
        dist_km, local_t = point_to_segment_projection(point, a, b)
        if dist_km < best_dist:
            best_dist = dist_km
            best_point = (a[0] + (b[0] - a[0]) * local_t, a[1] + (b[1] - a[1]) * local_t)
            if total > 1e-6:
                seg_len = cumulative[idx + 1] - cumulative[idx]
                best_progress = (cumulative[idx] + seg_len * local_t) / total
            else:
                best_progress = 0.0

    return best_dist, best_point, max(0.0, min(1.0, best_progress))


def prefetch_exact_coords(labels: list[str]) -> dict[str, tuple[float, float]]:
    """Batch-load cached coordinates for normalized non-hub labels in one Redis MGET."""
    keys_by_norm: dict[str, str] = {}
    for label in labels:
        if not label or geocode_bishkek(label):
            continue
        norm = _norm_text(label)
        if len(norm) >= 2 and norm not in keys_by_norm:
            keys_by_norm[norm] = f"birge:geo:exact:{norm}"

    if not keys_by_norm:
        return {}

    resolved: dict[str, tuple[float, float]] = {}
    norms = list(keys_by_norm.keys())
    redis_keys = [keys_by_norm[n] for n in norms]
    client = _get_geo_redis_client()
    if client is not None:
        try:
            raw_values = client.mget(redis_keys)
        except Exception as exc:
            _mark_geo_redis_failed(exc)
        else:
            for norm, raw in zip(norms, raw_values, strict=False):
                if not raw:
                    continue
                try:
                    parsed = json.loads(raw)
                    if isinstance(parsed, list) and len(parsed) == 2:
                        resolved[norm] = (float(parsed[0]), float(parsed[1]))
                except (TypeError, ValueError):
                    logger.warning("[GeoCache] Ignoring malformed batch entry for norm=%s", norm)
            return resolved

    now = time.monotonic()
    with _mem_cache_lock:
        for norm, key in keys_by_norm.items():
            entry = _mem_cache.get(key)
            if entry is None:
                continue
            expires_at, value = entry
            if expires_at < now:
                _mem_cache.pop(key, None)
                continue
            if isinstance(value, list) and len(value) == 2:
                resolved[norm] = (float(value[0]), float(value[1]))
    return resolved


def resolve_coords(
    label: Optional[str],
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    prefetched: Optional[dict[str, tuple[float, float]]] = None,
) -> Optional[tuple[float, float]]:
    """Use explicit coordinates when valid, otherwise fall back to curated hubs or cached geocodes."""
    if (
        isinstance(lat, (int, float))
        and isinstance(lng, (int, float))
        and not isinstance(lat, bool)
        and not isinstance(lng, bool)
        and math.isfinite(lat)
        and math.isfinite(lng)
    ):
        return (float(lat), float(lng))
    if label:
        hub = geocode_bishkek(label)
        if hub:
            return hub
        norm = _norm_text(label)
        if len(norm) >= 2:
            if prefetched is not None:
                return prefetched.get(norm)
            cached = _cache_get(f"birge:geo:exact:{norm}")
            if isinstance(cached, list) and len(cached) == 2:
                return (float(cached[0]), float(cached[1]))
    return None


async def resolve_coords_async(
    label: Optional[str],
    lat: Optional[float] = None,
    lng: Optional[float] = None,
) -> Optional[tuple[float, float]]:
    """Async variant of resolve_coords that falls back to Photon/Nominatim for street addresses."""
    existing = await asyncio.to_thread(resolve_coords, label, lat, lng)
    if existing:
        return existing
    if label and len(_norm_text(label)) >= 3:
        hits = await forward_geocode(label, limit=1)
        if hits:
            hit = hits[0]
            return (float(hit["lat"]), float(hit["lng"]))
    return None


def locations_match(loc_a: str, loc_b: str, radius_km: float = DEFAULT_CORRIDOR_KM) -> bool:
    """True when two location strings resolve within radius_km or overlap textually."""
    coords_a = geocode_bishkek(loc_a)
    coords_b = geocode_bishkek(loc_b)
    if coords_a and coords_b:
        return haversine_km(coords_a, coords_b) <= radius_km
    a_norm = _norm_text(loc_a)
    b_norm = _norm_text(loc_b)
    return bool(a_norm and b_norm and (a_norm in b_norm or b_norm in a_norm))


def adaptive_corridor_km(
    driver_len_km: float,
    base_km: float = DEFAULT_CORRIDOR_KM,
) -> float:
    """Scale corridor radius to the driver's route length on short urban trips."""
    if driver_len_km <= 0.3:
        return min(base_km, MIN_ADAPTIVE_CORRIDOR_KM)
    scaled = max(MIN_ADAPTIVE_CORRIDOR_KM, driver_len_km * ADAPTIVE_CORRIDOR_RATIO)
    return min(base_km, round(scaled, 3))


def assess_passenger_fit(
    driver_origin: Optional[tuple[float, float]],
    driver_dest: Optional[tuple[float, float]],
    pax_origin: Optional[tuple[float, float]],
    pax_dest: Optional[tuple[float, float]],
) -> dict[str, Optional[int] | Optional[float]]:
    """Measure how far a passenger's start/finish sit from the driver's line."""
    if not driver_origin or not driver_dest or not pax_origin or not pax_dest:
        return {
            "pickup_offset_m": None,
            "dropoff_offset_m": None,
            "detour_km": None,
            "detour_minutes": None,
        }
    pickup_km, _ = point_to_segment_projection(pax_origin, driver_origin, driver_dest)
    dropoff_km, _ = point_to_segment_projection(pax_dest, driver_origin, driver_dest)
    pickup_m = int(round(pickup_km * 1000.0))
    dropoff_m = int(round(dropoff_km * 1000.0))
    max_km = max(pickup_km, dropoff_km)
    detour_km = round(max_km, 2)
    detour_min = int(math.ceil((detour_km * URBAN_ROAD_FACTOR / URBAN_SPEED_KMH) * 60.0)) if detour_km >= 0.1 else 0
    return {
        "pickup_offset_m": pickup_m,
        "dropoff_offset_m": dropoff_m,
        "detour_km": detour_km,
        "detour_minutes": detour_min,
    }


def evaluate_trip_match(
    searcher_role: str,
    searcher_origin: str,
    searcher_dest: str,
    candidate_origin: str,
    candidate_dest: str,
    searcher_origin_coords: Optional[tuple[float, float]] = None,
    searcher_dest_coords: Optional[tuple[float, float]] = None,
    candidate_origin_coords: Optional[tuple[float, float]] = None,
    candidate_dest_coords: Optional[tuple[float, float]] = None,
    radius_km: float = DEFAULT_CORRIDOR_KM,
    corridor_km: float = DEFAULT_CORRIDOR_KM,
) -> tuple[bool, Optional[str], Optional[float]]:
    """Determine if two trips match by endpoints, driver corridor, or normalized text.

    Returns ``(matched, match_type, detour_km)`` where ``match_type`` is one of
    ``'exact'``, ``'corridor'``, ``'text'``, or ``None``.
    """
    s_o = searcher_origin_coords or geocode_bishkek(searcher_origin)
    s_d = searcher_dest_coords or geocode_bishkek(searcher_dest)
    c_o = candidate_origin_coords or geocode_bishkek(candidate_origin)
    c_d = candidate_dest_coords or geocode_bishkek(candidate_dest)

    if s_o and s_d and c_o and c_d:
        if searcher_role == "driver":
            drv_o, drv_d = s_o, s_d
            pax_o, pax_d = c_o, c_d
        else:
            drv_o, drv_d = c_o, c_d
            pax_o, pax_d = s_o, s_d

        drv_len = haversine_km(drv_o, drv_d)
        eff_radius = adaptive_corridor_km(drv_len, radius_km)
        eff_corridor = adaptive_corridor_km(drv_len, corridor_km)

        origin_dist = haversine_km(s_o, c_o)
        dest_dist = haversine_km(s_d, c_d)
        if origin_dist <= eff_radius and dest_dist <= eff_radius:
            avg_detour = round((origin_dist + dest_dist) / 2.0, 2)
            return True, "exact", avg_detour

        if drv_len >= 0.5:
            dist_p, t_p = point_to_segment_projection(pax_o, drv_o, drv_d)
            dist_d, t_d = point_to_segment_projection(pax_d, drv_o, drv_d)
            # Passenger pickup must precede dropoff along driver vector.
            forward_progress = (t_d - t_p) >= 0.08 or haversine_km(pax_o, pax_d) < 0.5 and t_p <= t_d
            if forward_progress and dist_p <= eff_corridor and dist_d <= eff_corridor:
                return True, "corridor", round(max(dist_p, dist_d), 2)
        return False, None, None

    # Fallback when either side has custom addresses without coordinates.
    s_on = _norm_text(searcher_origin)
    s_dn = _norm_text(searcher_dest)
    c_on = _norm_text(candidate_origin)
    c_dn = _norm_text(candidate_dest)
    from_ok = (
        haversine_km(s_o, c_o) <= radius_km
        if (s_o and c_o)
        else bool(s_on and c_on and (s_on in c_on or c_on in s_on))
    )
    to_ok = (
        haversine_km(s_d, c_d) <= radius_km
        if (s_d and c_d)
        else bool(s_dn and c_dn and (s_dn in c_dn or c_dn in s_dn))
    )
    if from_ok and to_ok:
        return True, "text", None
    return False, None, None


def estimate_route_metrics(
    origin_coords: Optional[tuple[float, float]],
    dest_coords: Optional[tuple[float, float]],
) -> tuple[Optional[float], Optional[int]]:
    """Fast deterministic distance (km) and ETA (minutes) estimate without network I/O."""
    if not origin_coords or not dest_coords:
        return None, None
    straight_km = haversine_km(origin_coords, dest_coords)
    road_km = round(max(0.4, straight_km * URBAN_ROAD_FACTOR), 1)
    eta_minutes = max(3, int(round((road_km / URBAN_SPEED_KMH) * 60.0)))
    return road_km, eta_minutes


def nearest_place(lat: float, lng: float, max_km: float = 15.0) -> Optional[Place]:
    """Return the catalog place closest to the coordinates, if within max_km."""
    best: Optional[Place] = None
    best_dist = max_km
    for place in PLACES:
        dist = haversine_km((lat, lng), (place.lat, place.lng))
        if dist <= best_dist:
            best_dist = dist
            best = place
    return best


def _nearest_hub_label(lat: float, lng: float, max_km: float = 15.0) -> Optional[str]:
    place = nearest_place(lat, lng, max_km=max_km)
    return place.name if place else None


def _in_pytest_without_override() -> bool:
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) and os.environ.get("BIRGE_ALLOW_LIVE_GEO_IN_TESTS") != "1"


async def _fetch_photon(query: str, limit: int) -> list[dict[str, Any]]:
    if _in_pytest_without_override() or _provider_in_backoff("photon"):
        return []
    params = {
        "q": f"{query}, Бишкек",
        "lat": BISHKEK_CENTER[0],
        "lon": BISHKEK_CENTER[1],
        "limit": limit,
    }
    client = _get_geo_http_client()
    resp = await client.get(f"{_photon_base_url()}/api/", params=params)
    if resp.status_code == 429:
        _record_geo_429("photon", resp)
        return []
    resp.raise_for_status()
    data = resp.json()

    results: list[dict[str, Any]] = []
    for feat in data.get("features") or []:
        coords = (feat.get("geometry") or {}).get("coordinates") or []
        props = feat.get("properties") or {}
        if len(coords) < 2:
            continue
        lng_val, lat_val = float(coords[0]), float(coords[1])
        # Keep suggestions inside Kyrgyzstan/Chuy viewport.
        if not (39.0 <= lat_val <= 43.5 and 69.0 <= lng_val <= 80.5):
            continue
        parts = [
            p
            for p in (
                props.get("name"),
                props.get("street"),
                props.get("housenumber"),
                props.get("district") or props.get("city"),
            )
            if p
        ]
        label = ", ".join(dict.fromkeys(str(p) for p in parts)) or str(query)
        results.append(
            {"label": label[:120], "lat": round(lat_val, 6), "lng": round(lng_val, 6), "source": "photon"}
        )
    return results


async def _fetch_nominatim_search(query: str, limit: int) -> list[dict[str, Any]]:
    if _in_pytest_without_override() or _provider_in_backoff("nominatim"):
        return []
    await _pace_nominatim()
    params = {
        "q": f"{query}, Бишкек, Кыргызстан",
        "format": "jsonv2",
        "limit": limit,
        "accept-language": "ru",
        "countrycodes": "kg",
    }
    client = _get_geo_http_client()
    resp = await client.get(f"{_nominatim_base_url()}/search", params=params)
    if resp.status_code == 429:
        _record_geo_429("nominatim", resp)
        return []
    resp.raise_for_status()
    rows = resp.json()

    results: list[dict[str, Any]] = []
    for row in rows or []:
        try:
            lat_val = float(row["lat"])
            lng_val = float(row["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        raw_name = str(row.get("display_name") or query)
        short_label = ", ".join(part.strip() for part in raw_name.split(",")[:2] if part.strip())
        results.append(
            {
                "label": (short_label or raw_name)[:120],
                "lat": round(lat_val, 6),
                "lng": round(lng_val, 6),
                "source": "nominatim",
            }
        )
    return results


def _format_nominatim_reverse(data: dict[str, Any]) -> Optional[str]:
    """Build a precise street/building or landmark label from Nominatim reverse JSON."""
    addr = data.get("address") or {}
    road = (
        addr.get("road")
        or addr.get("pedestrian")
        or addr.get("footway")
        or addr.get("residential")
        or addr.get("path")
    )
    area = (
        addr.get("quarter")
        or addr.get("suburb")
        or addr.get("neighbourhood")
        or addr.get("village")
        or addr.get("town")
        or addr.get("city_district")
    )
    house = addr.get("house_number")

    base_primary = road or area
    if base_primary and house:
        street_label = f"{base_primary}, {house}"
    else:
        street_label = str(base_primary) if base_primary else ""

    poi_name = str(data.get("name") or "").strip()
    if poi_name and poi_name.lower() not in ("бишкек", "bishkek", "кыргызстан", "kyrgyzstan"):
        if street_label:
            if poi_name.lower() in street_label.lower():
                return street_label[:120]
            combined = f"{poi_name} ({street_label})"
            return (combined if len(combined) <= 120 else street_label)[:120]
        return poi_name[:120]

    if street_label:
        return street_label[:120]
    display_name = str(data.get("display_name") or "").split(",")[0].strip()
    return display_name[:120] if display_name else None


async def _fetch_nominatim_reverse(lat: float, lng: float) -> Optional[str]:
    if _in_pytest_without_override() or _provider_in_backoff("nominatim"):
        return None
    await _pace_nominatim()
    params = {
        "lat": lat,
        "lon": lng,
        "format": "jsonv2",
        "addressdetails": 1,
        "zoom": 18,
        "accept-language": "ru",
    }
    client = _get_geo_http_client()
    resp = await client.get(f"{_nominatim_base_url()}/reverse", params=params)
    if resp.status_code == 429:
        _record_geo_429("nominatim", resp)
        return None
    resp.raise_for_status()
    data = resp.json()
    return _format_nominatim_reverse(data)


async def _fetch_photon_reverse(lat: float, lng: float) -> Optional[str]:
    if _in_pytest_without_override() or _provider_in_backoff("photon"):
        return None
    params = {"lat": lat, "lon": lng}
    client = _get_geo_http_client()
    resp = await client.get(f"{_photon_base_url()}/reverse", params=params)
    if resp.status_code == 429:
        _record_geo_429("photon", resp)
        return None
    resp.raise_for_status()
    data = resp.json()
    features = data.get("features") or []
    if not features:
        return None
    props = (features[0] or {}).get("properties") or {}
    street = props.get("street") or props.get("district") or props.get("locality")
    house = props.get("housenumber")
    name = str(props.get("name") or "").strip()
    street_label = f"{street}, {house}" if (street and house) else (str(street) if street else "")
    if name and name.lower() not in ("бишкек", "bishkek"):
        if street_label and name.lower() not in street_label.lower():
            combined = f"{name} ({street_label})"
            return (combined if len(combined) <= 120 else street_label)[:120]
        return (street_label or name)[:120]
    return street_label[:120] if street_label else None


async def _fetch_osrm_route(
    from_coords: tuple[float, float],
    to_coords: tuple[float, float],
) -> Optional[dict[str, Any]]:
    if _in_pytest_without_override() or _provider_in_backoff("osrm"):
        return None
    url = (
        f"{_osrm_base_url()}/route/v1/driving/"
        f"{from_coords[1]:.6f},{from_coords[0]:.6f};{to_coords[1]:.6f},{to_coords[0]:.6f}"
    )
    params = {"overview": "full", "geometries": "geojson"}
    client = _get_geo_http_client()
    resp = await client.get(url, params=params)
    if resp.status_code == 429:
        _record_geo_429("osrm", resp)
        return None
    resp.raise_for_status()
    payload = resp.json()
    routes = payload.get("routes") or []
    if not routes:
        return None
    best = routes[0]
    raw_coords = ((best.get("geometry") or {}).get("coordinates") or [])
    if len(raw_coords) < 2:
        return None
    # Downsample to keep Redis cache small (~2 KB vs ~10 KB) while preserving route shape.
    geometry = _downsample_geometry(raw_coords, max_points=100)
    distance_km = round(max(0.2, float(best.get("distance", 0.0)) / 1000.0), 1)
    eta_minutes = max(2, int(round(float(best.get("duration", 0.0)) / 60.0)))
    return {
        "distance_km": distance_km,
        "eta_minutes": eta_minutes,
        "geometry": geometry,
        "source": "osrm",
    }


async def forward_geocode(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Resolve an address string via local hub cache, Redis/memory TTL cache, Photon, and Nominatim."""
    norm = _norm_text(query)
    if len(norm) < 2:
        return []

    local = suggest_local_hubs(norm, limit=limit)
    if len(local) >= limit:
        return local[:limit]

    cache_key = f"birge:geo:fwd:{norm}"
    cached = await asyncio.to_thread(_cache_get, cache_key)
    if isinstance(cached, list):
        return cached[:limit]

    async def _load_forward() -> list[dict[str, Any]]:
        fetch_limit = max(limit, 5)
        remote: list[dict[str, Any]] = []
        try:
            remote = await _fetch_photon(norm, limit=fetch_limit)
        except Exception as exc:
            logger.debug("[Geo] Photon forward geocode failed: %s", type(exc).__name__)
        if not remote:
            try:
                remote = await _fetch_nominatim_search(norm, limit=fetch_limit)
            except Exception as exc:
                logger.debug("[Geo] Nominatim forward geocode failed: %s", type(exc).__name__)

        combined = list(local)
        seen = {item["label"].lower() for item in combined}
        for item in remote:
            key = str(item.get("label", "")).lower()
            if key and key not in seen:
                seen.add(key)
                combined.append(item)
            if len(combined) >= fetch_limit:
                break

        if combined:
            entries: list[tuple[str, Any, int]] = [(cache_key, combined, GEO_CACHE_TTL_SECONDS)]
            for item in combined:
                item_norm = _norm_text(str(item.get("label") or ""))
                if item_norm and item.get("lat") is not None and item.get("lng") is not None:
                    entries.append((
                        f"birge:geo:exact:{item_norm}",
                        [float(item["lat"]), float(item["lng"])],
                        GEO_CACHE_TTL_SECONDS,
                    ))
            await asyncio.to_thread(_cache_set_many, entries)
        else:
            await asyncio.to_thread(_cache_set, cache_key, [], GEO_MISS_CACHE_TTL_SECONDS)
        return combined

    combined = await _singleflight(cache_key, _load_forward)
    return combined[:limit]


async def reverse_geocode(lat: float, lng: float) -> dict[str, Any]:
    """Resolve coordinates into a human-readable street or nearest hub label."""
    lat_r = round(float(lat), 4)
    lng_r = round(float(lng), 4)
    cache_key = f"birge:geo:rev:{lat_r}:{lng_r}"
    cached = await asyncio.to_thread(_cache_get, cache_key)
    if isinstance(cached, dict) and cached.get("label"):
        return cached

    async def _load_reverse() -> dict[str, Any]:
        label: Optional[str] = None
        source = "hub_fallback"
        # Photon-first avoids serializing every uncached lookup behind Nominatim's 1 req/s policy.
        try:
            label = await _fetch_photon_reverse(lat, lng)
            if label:
                source = "photon"
        except Exception as exc:
            logger.debug("[Geo] Photon reverse geocode failed: %s", type(exc).__name__)

        if not label:
            try:
                label = await _fetch_nominatim_reverse(lat, lng)
                if label:
                    source = "nominatim"
            except Exception as exc:
                logger.debug("[Geo] Nominatim reverse geocode failed: %s", type(exc).__name__)

        if not label:
            label = _nearest_hub_label(lat, lng)
        if not label:
            label = f"Бишкек ({lat:.3f}, {lng:.3f})"

        result = {"label": label, "lat": float(lat), "lng": float(lng), "source": source}
        ttl = GEO_FALLBACK_CACHE_TTL_SECONDS if source == "hub_fallback" else GEO_CACHE_TTL_SECONDS
        entries: list[tuple[str, Any, int]] = [(cache_key, result, ttl)]
        label_norm = _norm_text(label)
        if label_norm and source != "hub_fallback":
            entries.append((
                f"birge:geo:exact:{label_norm}",
                [float(lat), float(lng)],
                GEO_CACHE_TTL_SECONDS,
            ))
        await asyncio.to_thread(_cache_set_many, entries)
        return result

    return await _singleflight(cache_key, _load_reverse)


async def get_route_preview(
    from_coords: tuple[float, float],
    to_coords: tuple[float, float],
) -> dict[str, Any]:
    """Compute driving route geometry, distance_km, and eta_minutes via OSRM + fallback."""
    key = (
        f"birge:geo:route:{from_coords[0]:.4f},{from_coords[1]:.4f}:"
        f"{to_coords[0]:.4f},{to_coords[1]:.4f}"
    )
    cached = await asyncio.to_thread(_cache_get, key)
    if isinstance(cached, dict) and cached.get("geometry"):
        return cached

    async def _load_route() -> dict[str, Any]:
        route_data: Optional[dict[str, Any]] = None
        try:
            route_data = await _fetch_osrm_route(from_coords, to_coords)
        except Exception as exc:
            logger.debug("[Geo] OSRM route failed: %s", type(exc).__name__)

        if route_data is None:
            dist_km, eta_min = estimate_route_metrics(from_coords, to_coords)
            route_data = {
                "distance_km": dist_km or 0.4,
                "eta_minutes": eta_min or 3,
                "geometry": [
                    [round(from_coords[0], 6), round(from_coords[1], 6)],
                    [round(to_coords[0], 6), round(to_coords[1], 6)],
                ],
                "source": "haversine_fallback",
            }

        payload = {
            "origin_lat": round(from_coords[0], 6),
            "origin_lng": round(from_coords[1], 6),
            "dest_lat": round(to_coords[0], 6),
            "dest_lng": round(to_coords[1], 6),
            **route_data,
        }
        route_ttl = (
            ROUTE_FALLBACK_CACHE_TTL_SECONDS
            if payload.get("source") == "haversine_fallback"
            else ROUTE_CACHE_TTL_SECONDS
        )
        await asyncio.to_thread(_cache_set, key, payload, route_ttl)
        return payload

    return await _singleflight(key, _load_route)
