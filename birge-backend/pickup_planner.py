"""Carpool pickup clustering (~350m) and optimal along-route meeting-point planner."""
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
MAX_CLUSTER_DIAMETER_M = 500.0
MAX_WALK_M = 450.0
ON_ROUTE_SNAP_M = 300.0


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


def cluster_passengers(
    passengers: list[dict[str, Any]],
    radius_m: float = DEFAULT_CLUSTER_RADIUS_M,
) -> list[list[dict[str, Any]]]:
    """Group nearby passengers into clusters whose pairwise span stays bounded."""
    clusters: list[list[dict[str, Any]]] = []
    for item in passengers:
        coords = (float(item["lat"]), float(item["lng"]))
        placed = False
        for cluster in clusters:
            centroid = (
                sum(p["lat"] for p in cluster) / len(cluster),
                sum(p["lng"] for p in cluster) / len(cluster),
            )
            dist_to_centroid_m = haversine_km(coords, centroid) * 1000.0
            max_pair_m = max(
                haversine_km(coords, (p["lat"], p["lng"])) * 1000.0 for p in cluster
            )
            if dist_to_centroid_m <= radius_m and max_pair_m <= MAX_CLUSTER_DIAMETER_M:
                cluster.append(item)
                placed = True
                break
        if not placed:
            clusters.append([item])
    return clusters


def _choose_meeting_point(
    cluster: list[dict[str, Any]],
    driver_origin: tuple[float, float],
    driver_dest: tuple[float, float],
) -> tuple[tuple[float, float], float, float]:
    """Return (meeting_coords, progress_t_along_route, detour_km_for_stop)."""
    centroid = (
        sum(float(p["lat"]) for p in cluster) / len(cluster),
        sum(float(p["lng"]) for p in cluster) / len(cluster),
    )
    dist_km, t_proj = point_to_segment_projection(centroid, driver_origin, driver_dest)
    route_snap = _point_along_segment(driver_origin, driver_dest, t_proj)

    # For multiple passengers near the driver's corridor, snap directly onto the route
    # as long as nobody has to walk beyond MAX_WALK_M.
    if len(cluster) >= 2:
        max_walk_at_snap = max(
            haversine_km((float(p["lat"]), float(p["lng"])), route_snap) * 1000.0
            for p in cluster
        )
        if max_walk_at_snap <= ON_ROUTE_SNAP_M:
            return route_snap, t_proj, 0.0

        # Otherwise pull centroid slightly (30%) toward the driver's corridor while
        # ensuring every passenger stays within MAX_WALK_M of the meeting point.
        compromise = _interpolate_point(centroid, route_snap, 0.30)
        max_walk_at_comp = max(
            haversine_km((float(p["lat"]), float(p["lng"])), compromise) * 1000.0
            for p in cluster
        )
        chosen = compromise if max_walk_at_comp <= MAX_WALK_M else centroid
        chosen_dist_km, chosen_t = point_to_segment_projection(chosen, driver_origin, driver_dest)
        return chosen, chosen_t, round(chosen_dist_km * 2.0 * URBAN_ROAD_FACTOR, 2)

    # Single passenger close to driver route -> suggest short walk to route corridor.
    if dist_km * 1000.0 <= 200.0:
        return route_snap, t_proj, 0.0
    return centroid, t_proj, round(dist_km * 2.0 * URBAN_ROAD_FACTOR, 2)


async def build_pickup_plan(
    driver_origin: Optional[tuple[float, float]],
    driver_dest: Optional[tuple[float, float]],
    passengers: list[dict[str, Any]],
    *,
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
            "stops": [],
            "total_detour_km": 0.0,
            "total_detour_minutes": 0,
            "summary": None,
        }

    clusters = cluster_passengers(valid_passengers, radius_m=radius_m)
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

    raw_stops: list[dict[str, Any]] = []
    for cluster, (meeting, t_along, _), label in zip(
        clusters, resolved_clusters, labels, strict=True
    ):
        pax_items = []
        for p in cluster:
            walk_m = round(
                haversine_km((float(p["lat"]), float(p["lng"])), meeting) * 1000.0
            )
            pax_items.append(
                {
                    "user_id": int(p["user_id"]),
                    "name": p.get("name"),
                    "origin": p.get("origin"),
                    "walk_distance_m": int(walk_m),
                }
            )
        raw_stops.append(
            {
                "lat": round(meeting[0], 6),
                "lng": round(meeting[1], 6),
                "label": label,
                "t_along_route": round(float(t_along), 4),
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

    mode = "single_meeting_point" if len(raw_stops) == 1 else "ordered_stops"
    if mode == "single_meeting_point" and len(valid_passengers) >= 2:
        summary = (
            f"Все {len(valid_passengers)} попутчика рядом: общая точка сбора — "
            f"{raw_stops[0]['label']}"
        )
    elif mode == "single_meeting_point":
        summary = f"Точка посадки по пути: {raw_stops[0]['label']}"
    else:
        summary = (
            f"Оптимальные остановки по маршруту: {len(raw_stops)} "
            f"(+{total_detour_km} км, +{total_detour_minutes} мин)"
        )

    return {
        "mode": mode,
        "cluster_radius_m": int(radius_m),
        "stops": raw_stops,
        "total_detour_km": total_detour_km,
        "total_detour_minutes": total_detour_minutes,
        "summary": summary,
    }
