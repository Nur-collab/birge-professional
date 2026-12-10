"""Carpool pickup clustering and along-route meeting-point planner.

The driver stays on the published route: every meeting point is a projection
onto the origin -> destination segment.  Passengers who are already on the
corridor are therefore never pulled away from it just to shorten somebody
else's walk.  Nearby passengers share one stop while their projections are
close along the route, so a fourth passenger walks to the group instead of
forcing the driver to make another stop.
"""
from __future__ import annotations

import asyncio
import math
from typing import Any, Optional

from geo import (
    URBAN_ROAD_FACTOR,
    URBAN_SPEED_KMH,
    haversine_km,
    nearest_place,
    point_to_segment_projection,
    reverse_geocode,
)

DEFAULT_CLUSTER_RADIUS_M = 350.0
MAX_CLUSTER_SPAN_M = 350.0
ON_ROUTE_M = 60.0


def _interpolate_point(
    a: tuple[float, float],
    b: tuple[float, float],
    ratio: float,
) -> tuple[float, float]:
    return (
        a[0] + (b[0] - a[0]) * ratio,
        a[1] + (b[1] - a[1]) * ratio,
    )


def _point_along_segment(
    seg_start: tuple[float, float],
    seg_end: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    clamped = max(0.0, min(1.0, t))
    return _interpolate_point(seg_start, seg_end, clamped)


def _project_passenger(
    passenger: dict[str, Any],
    driver_origin: tuple[float, float],
    driver_dest: tuple[float, float],
) -> dict[str, Any]:
    coords = (float(passenger["lat"]), float(passenger["lng"]))
    offset_km, t = point_to_segment_projection(coords, driver_origin, driver_dest)
    snap = _point_along_segment(driver_origin, driver_dest, t)
    return {
        **passenger,
        "coords": coords,
        "t": t,
        "snap": snap,
        "offset_m": offset_km * 1000.0,
    }


def _cluster_projections(
    projections: list[dict[str, Any]],
    radius_m: float,
    route_length_m: float,
) -> list[list[dict[str, Any]]]:
    """Group route-ordered passengers whose projections stay close together.

    A chained sequence (0 m, 300 m, 600 m) must not collapse into one stop:
    both the gap to the previous passenger and the full span from the first
    passenger are bounded.
    """
    clusters: list[list[dict[str, Any]]] = []
    for item in projections:
        if clusters:
            cluster = clusters[-1]
            previous = cluster[-1]
            gap_m = abs(item["t"] - previous["t"]) * route_length_m
            span_m = abs(item["t"] - cluster[0]["t"]) * route_length_m
            near_m = min(
                haversine_km(item["coords"], other["coords"]) * 1000.0
                for other in cluster
            )
            max_pair_m = max(
                haversine_km(item["coords"], other["coords"]) * 1000.0
                for other in cluster
            )
            limit_m = max(radius_m, MAX_CLUSTER_SPAN_M)
            if (
                span_m <= MAX_CLUSTER_SPAN_M
                and max_pair_m <= limit_m
                and (gap_m <= radius_m or near_m <= radius_m)
            ):
                cluster.append(item)
                continue
        clusters.append([item])
    return clusters


def _destination_coords(passenger: dict[str, Any]) -> Optional[tuple[float, float]]:
    lat = passenger.get("dest_lat")
    lng = passenger.get("dest_lng")
    if lat is None or lng is None:
        return None
    return (float(lat), float(lng))


def _choose_meeting_point(
    cluster: list[dict[str, Any]],
    driver_origin: tuple[float, float],
    driver_dest: tuple[float, float],
) -> tuple[tuple[float, float], float, list[float]]:
    """Pick an on-route point that minimizes walking, preferring on-route passengers."""
    mean_t = sum(item["t"] for item in cluster) / len(cluster)
    candidate_ts = {round(item["t"], 6) for item in cluster}
    candidate_ts.add(round(mean_t, 6))
    candidate_ts.add(round((min(item["t"] for item in cluster) + max(item["t"] for item in cluster)) / 2.0, 6))

    best: Optional[tuple[tuple[float, float, float], tuple[float, float], list[float]]] = None
    for t in candidate_ts:
        meeting = _point_along_segment(driver_origin, driver_dest, t)
        walks = [
            haversine_km(item["coords"], meeting) * 1000.0
            for item in cluster
        ]
        total_walk = sum(walks)
        # Do not move a passenger who was already standing on the corridor:
        # every extra metre there is a needless walk caused by the group.
        on_route_penalty = sum(
            max(0.0, walk - ON_ROUTE_M) * 5.0
            for item, walk in zip(cluster, walks, strict=True)
            if item["offset_m"] <= ON_ROUTE_M
        )
        score = total_walk + on_route_penalty
        key = (score, max(walks), abs(t - mean_t))
        if best is None or key < best[0]:
            best = (key, (meeting, t), walks)

    assert best is not None
    (meeting, t), walks = best[1], best[2]
    return meeting, t, walks


def _spread_m(cluster: list[dict[str, Any]]) -> float:
    if len(cluster) < 2:
        return 0.0
    return max(
        haversine_km(a["coords"], b["coords"]) * 1000.0
        for index, a in enumerate(cluster)
        for b in cluster[index + 1:]
    )


async def build_pickup_plan(
    driver_origin: Optional[tuple[float, float]],
    driver_dest: Optional[tuple[float, float]],
    passengers: list[dict[str, Any]],
    *,
    driver_origin_label: Optional[str] = None,
    driver_dest_label: Optional[str] = None,
    radius_m: float = DEFAULT_CLUSTER_RADIUS_M,
    resolve_labels: bool = True,
) -> dict[str, Any]:
    """Compute clustered / along-route optimal pickup points for driver + passengers."""
    valid_passengers = [
        p for p in passengers if p.get("lat") is not None and p.get("lng") is not None
    ]
    if not driver_origin or not driver_dest or not valid_passengers:
        return {
            "mode": "empty",
            "cluster_radius_m": int(radius_m),
            "driver_origin": driver_origin_label,
            "driver_destination": driver_dest_label,
            "driver_origin_lat": round(driver_origin[0], 6) if driver_origin else None,
            "driver_origin_lng": round(driver_origin[1], 6) if driver_origin else None,
            "driver_dest_lat": round(driver_dest[0], 6) if driver_dest else None,
            "driver_dest_lng": round(driver_dest[1], 6) if driver_dest else None,
            "stops": [],
            "total_detour_km": 0.0,
            "total_detour_minutes": 0,
            "summary": None,
        }

    route_length_m = haversine_km(driver_origin, driver_dest) * 1000.0
    projections = [
        _project_passenger(p, driver_origin, driver_dest)
        for p in valid_passengers
    ]
    projections.sort(key=lambda item: item["t"])
    clusters = _cluster_projections(projections, radius_m, route_length_m)

    resolved_clusters = [
        _choose_meeting_point(cluster, driver_origin, driver_dest)
        for cluster in clusters
    ]

    async def _resolve_label(meeting: tuple[float, float]) -> str:
        place = nearest_place(meeting[0], meeting[1], max_km=5.0)
        label: Optional[str] = place.name if place else None
        if resolve_labels:
            try:
                rev = await reverse_geocode(meeting[0], meeting[1])
                if rev and rev.get("label"):
                    label = str(rev["label"])
            except Exception:
                pass
        return label or f"{meeting[0]:.4f}, {meeting[1]:.4f}"

    labels = await asyncio.gather(
        *(_resolve_label(meeting) for meeting, _, _ in resolved_clusters)
    )

    # Precompute along-route dropoff projections and unique labels.
    dropoff_by_uid: dict[int, dict[str, Any]] = {}
    unique_dropoff_coords: dict[tuple[float, float], tuple[float, float]] = {}
    for p in valid_passengers:
        uid = int(p["user_id"])
        dest = _destination_coords(p)
        if not dest:
            continue
        d_offset_km, d_t = point_to_segment_projection(dest, driver_origin, driver_dest)
        snap = _point_along_segment(driver_origin, driver_dest, d_t)
        near_finish = haversine_km(snap, driver_dest) * 1000.0 <= 120.0
        if near_finish:
            snap = driver_dest
            walk_m = int(round(haversine_km(dest, driver_dest) * 1000.0))
        else:
            walk_m = int(round(d_offset_km * 1000.0))
        rounded = (round(snap[0], 4), round(snap[1], 4))
        if not (near_finish and driver_dest_label):
            unique_dropoff_coords.setdefault(rounded, snap)
        dropoff_by_uid[uid] = {
            "lat": round(snap[0], 6),
            "lng": round(snap[1], 6),
            "walk_m": walk_m,
            "near_finish": near_finish,
            "key": rounded,
        }

    dropoff_labels: dict[tuple[float, float], str] = {}
    if unique_dropoff_coords:
        keys = list(unique_dropoff_coords.keys())
        resolved_dropoffs = await asyncio.gather(
            *(_resolve_label(unique_dropoff_coords[k]) for k in keys)
        )
        dropoff_labels = dict(zip(keys, resolved_dropoffs, strict=True))

    raw_stops: list[dict[str, Any]] = []
    for cluster, (meeting, t_along, walks), label in zip(
        clusters, resolved_clusters, labels, strict=True
    ):
        pax_items = []
        cluster_destinations: list[tuple[float, float]] = []
        for passenger, walk_m in zip(cluster, walks, strict=True):
            uid = int(passenger["user_id"])
            destination = _destination_coords(passenger)
            if destination:
                cluster_destinations.append(destination)
            drop_info = dropoff_by_uid.get(uid)
            drop_label = (
                (driver_dest_label if drop_info["near_finish"] and driver_dest_label else dropoff_labels.get(drop_info["key"]))
                if drop_info
                else None
            )
            pax_items.append(
                {
                    "user_id": uid,
                    "name": passenger.get("name"),
                    "origin": passenger.get("origin"),
                    "origin_lat": round(float(passenger["lat"]), 6),
                    "origin_lng": round(float(passenger["lng"]), 6),
                    "destination": passenger.get("destination"),
                    "dest_lat": round(destination[0], 6) if destination else None,
                    "dest_lng": round(destination[1], 6) if destination else None,
                    "walk_distance_m": int(round(walk_m)),
                    "route_offset_m": int(round(passenger["offset_m"])),
                    "on_route": passenger["offset_m"] <= ON_ROUTE_M,
                    "dropoff_delta_m": (
                        int(round(haversine_km(destination, driver_dest) * 1000.0))
                        if destination
                        else 0
                    ),
                    "dropoff_lat": drop_info["lat"] if drop_info else None,
                    "dropoff_lng": drop_info["lng"] if drop_info else None,
                    "dropoff_label": drop_label,
                    "dropoff_walk_m": drop_info["walk_m"] if drop_info else 0,
                }
            )
        stop_dropoff_spread = 0.0
        if len(cluster_destinations) >= 2:
            stop_dropoff_spread = max(
                haversine_km(a, b) * 1000.0
                for index, a in enumerate(cluster_destinations)
                for b in cluster_destinations[index + 1:]
            )
        raw_stops.append(
            {
                "lat": round(meeting[0], 6),
                "lng": round(meeting[1], 6),
                "label": label,
                "t_along_route": round(float(t_along), 4),
                "spread_m": int(round(_spread_m(cluster))),
                "max_walk_m": int(round(max(walks))),
                "dropoff_spread_m": int(round(stop_dropoff_spread)),
                "passengers": pax_items,
            }
        )

    # Order pickup stops strictly along the driver's forward route.
    raw_stops.sort(key=lambda s: s["t_along_route"])
    for idx, stop in enumerate(raw_stops, start=1):
        stop["index"] = idx

    # Estimate total road detour across ordered stops compared to direct A -> B.
    direct_km = haversine_km(driver_origin, driver_dest) * URBAN_ROAD_FACTOR
    waypoints = [driver_origin, *((s["lat"], s["lng"]) for s in raw_stops), driver_dest]
    path_km = 0.0
    for a, b in zip(waypoints, waypoints[1:], strict=False):
        path_km += haversine_km(a, b) * URBAN_ROAD_FACTOR

    total_detour_km = round(max(0.0, path_km - direct_km), 1)
    total_detour_minutes = int(
        math.ceil((total_detour_km / URBAN_SPEED_KMH) * 60.0)
    ) if total_detour_km >= 0.2 else 0

    dropoff_spread_m = 0.0
    all_destinations = [
        destination
        for passenger in valid_passengers
        if (destination := _destination_coords(passenger))
    ]
    if len(all_destinations) >= 2:
        dropoff_spread_m = max(
            haversine_km(a, b) * 1000.0
            for index, a in enumerate(all_destinations)
            for b in all_destinations[index + 1:]
        )

    if len(raw_stops) == 1:
        mode = "single_meeting_point"
        stop = raw_stops[0]
        walks = [p["walk_distance_m"] for p in stop["passengers"]]
        walk_range = (
            f"{min(walks)}–{max(walks)} м"
            if min(walks) != max(walks)
            else f"{max(walks)} м"
        )
        if len(valid_passengers) >= 2:
            summary = (
                f"Попутчиков рядом: {len(valid_passengers)} "
                f"(разброс {stop['spread_m']} м). Общая точка сбора — {stop['label']}. "
                f"Пешком: {walk_range}."
            )
        else:
            summary = f"Точка посадки по пути: {stop['label']}. Пешком: {walk_range}."
    else:
        mode = "ordered_stops"
        has_grouped = any(len(s["passengers"]) >= 2 for s in raw_stops)
        summary = (
            f"Остановок по маршруту: {len(raw_stops)}. Близкие попутчики объединены."
            if has_grouped
            else f"Точек посадки по маршруту: {len(raw_stops)}."
        )
        if total_detour_km >= 0.2:
            summary += f" Объезд: +{total_detour_km} км, +{total_detour_minutes} мин."

    if dropoff_spread_m >= 30.0:
        summary += f" Высадка: разброс {int(round(dropoff_spread_m))} м."

    return {
        "mode": mode,
        "cluster_radius_m": int(radius_m),
        "driver_origin": driver_origin_label,
        "driver_destination": driver_dest_label,
        "driver_origin_lat": round(driver_origin[0], 6),
        "driver_origin_lng": round(driver_origin[1], 6),
        "driver_dest_lat": round(driver_dest[0], 6),
        "driver_dest_lng": round(driver_dest[1], 6),
        "stops": raw_stops,
        "dropoff_spread_m": int(round(dropoff_spread_m)),
        "total_detour_km": total_detour_km,
        "total_detour_minutes": total_detour_minutes,
        "summary": summary,
    }
