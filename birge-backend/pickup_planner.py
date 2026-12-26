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
    point_to_polyline_projection,
    polyline_point_at,
    reverse_geocode,
)

DEFAULT_CLUSTER_RADIUS_M = 350.0
MAX_CLUSTER_SPAN_M = 350.0
ON_ROUTE_M = 80.0
PASSENGER_WALK_SHARE = 0.65
DRIVER_DETOUR_SHARE = 0.35
MAX_DRIVER_SHIFT_M = 280.0
_HUB_DIRECT_MATCH_KM = 0.25


def _interpolate_point(
    a: tuple[float, float],
    b: tuple[float, float],
    ratio: float,
) -> tuple[float, float]:
    return (
        a[0] + (b[0] - a[0]) * ratio,
        a[1] + (b[1] - a[1]) * ratio,
    )


def _project_passenger(
    passenger: dict[str, Any],
    route_polyline: list[tuple[float, float]],
) -> dict[str, Any]:
    coords = (float(passenger["lat"]), float(passenger["lng"]))
    offset_km, snap, t = point_to_polyline_projection(coords, route_polyline)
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
                span_m <= limit_m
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
    route_polyline: list[tuple[float, float]],
) -> tuple[tuple[float, float], tuple[float, float], int, float, list[float]]:
    """Pick a 65/35 compromise meeting point anchored on the driver's real road polyline.

    Passengers already standing on the road corridor (<= ON_ROUTE_M) keep the stop on
    the road (0 m driver shift). Otherwise the meeting point shifts up to 35% of the
    way toward the group's centroid (capped at MAX_DRIVER_SHIFT_M) so the driver makes
    at most a minimal detour while passengers walk ~65% to meet along the corridor.
    """
    mean_t = sum(item["t"] for item in cluster) / len(cluster)
    candidate_ts = {round(item["t"], 6) for item in cluster}
    candidate_ts.add(round(mean_t, 6))
    candidate_ts.add(round((min(item["t"] for item in cluster) + max(item["t"] for item in cluster)) / 2.0, 6))

    best: Optional[tuple[tuple[float, float, float], tuple[float, float], float]] = None
    for t in candidate_ts:
        road_pt = polyline_point_at(route_polyline, t)
        walks = [
            haversine_km(item["coords"], road_pt) * 1000.0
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
            best = (key, road_pt, t)

    assert best is not None
    road_point, best_t = best[1], best[2]

    has_on_route = any(item["offset_m"] <= ON_ROUTE_M for item in cluster)
    if has_on_route:
        meeting = road_point
        driver_shift_m = 0
    else:
        centroid = (
            sum(item["coords"][0] for item in cluster) / len(cluster),
            sum(item["coords"][1] for item in cluster) / len(cluster),
        )
        dist_m = haversine_km(road_point, centroid) * 1000.0
        if dist_m <= ON_ROUTE_M:
            meeting = road_point
            driver_shift_m = 0
        else:
            shift_m = min(MAX_DRIVER_SHIFT_M, dist_m * DRIVER_DETOUR_SHARE)
            ratio = min(DRIVER_DETOUR_SHARE, shift_m / dist_m)
            meeting = _interpolate_point(road_point, centroid, ratio)
            driver_shift_m = int(round(haversine_km(road_point, meeting) * 1000.0))

    walks = [
        haversine_km(item["coords"], meeting) * 1000.0
        for item in cluster
    ]
    return meeting, road_point, driver_shift_m, best_t, walks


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
    route_geometry: Optional[list[list[float]] | list[tuple[float, float]]] = None,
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

    parsed_poly = [
        (float(pt[0]), float(pt[1]))
        for pt in (route_geometry or [])
        if isinstance(pt, (list, tuple)) and len(pt) >= 2
    ]
    route_polyline = parsed_poly if len(parsed_poly) >= 2 else [driver_origin, driver_dest]
    route_length_m = sum(
        haversine_km(a, b) * 1000.0
        for a, b in zip(route_polyline, route_polyline[1:], strict=False)
    )
    projections = [
        _project_passenger(p, route_polyline)
        for p in valid_passengers
    ]
    projections.sort(key=lambda item: item["t"])
    clusters = _cluster_projections(projections, radius_m, route_length_m)

    resolved_clusters = [
        _choose_meeting_point(cluster, route_polyline)
        for cluster in clusters
    ]

    resolved_label_cache: dict[tuple[float, float], str] = {}

    async def _resolve_label(meeting: tuple[float, float]) -> str:
        rounded = (round(meeting[0], 4), round(meeting[1], 4))
        if rounded in resolved_label_cache:
            return resolved_label_cache[rounded]
        place = nearest_place(meeting[0], meeting[1], max_km=5.0)
        label: Optional[str] = place.name if place else None
        place_dist_km = (
            haversine_km(meeting, (place.lat, place.lng)) if place else math.inf
        )
        # Skip remote reverse geocode when a known Bishkek hub is right here (<=250m).
        if resolve_labels and place_dist_km > _HUB_DIRECT_MATCH_KM:
            try:
                rev = await reverse_geocode(meeting[0], meeting[1])
                if rev and rev.get("label"):
                    label = str(rev["label"])
            except Exception:
                pass
        final_label = label or f"{meeting[0]:.4f}, {meeting[1]:.4f}"
        resolved_label_cache[rounded] = final_label
        return final_label

    unique_pickup_coords: dict[tuple[float, float], tuple[float, float]] = {}
    for meeting, _, _, _, _ in resolved_clusters:
        unique_pickup_coords.setdefault((round(meeting[0], 4), round(meeting[1], 4)), meeting)
    await asyncio.gather(*(_resolve_label(pt) for pt in unique_pickup_coords.values()))
    labels = [
        resolved_label_cache[(round(meeting[0], 4), round(meeting[1], 4))]
        for meeting, _, _, _, _ in resolved_clusters
    ]

    # Precompute along-route dropoff projections and unique labels.
    dropoff_by_uid: dict[int, dict[str, Any]] = {}
    unique_dropoff_coords: dict[tuple[float, float], tuple[float, float]] = {}
    for p in valid_passengers:
        uid = int(p["user_id"])
        dest = _destination_coords(p)
        if not dest:
            continue
        d_offset_km, snap, _ = point_to_polyline_projection(dest, route_polyline)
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
        missing_keys = [k for k in unique_dropoff_coords if k not in resolved_label_cache]
        if missing_keys:
            await asyncio.gather(
                *(_resolve_label(unique_dropoff_coords[k]) for k in missing_keys)
            )
        dropoff_labels = {k: resolved_label_cache[k] for k in unique_dropoff_coords}

    raw_stops: list[dict[str, Any]] = []
    for cluster, (meeting, road_point, driver_shift_m, t_along, walks), label in zip(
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
                "route_lat": round(road_point[0], 6),
                "route_lng": round(road_point[1], 6),
                "driver_shift_m": driver_shift_m,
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

    # Estimate road detour from small 35/65 shifts off the polyline + inter-stop jogs.
    shift_detour_km = sum(
        (2.0 * (s.get("driver_shift_m", 0) / 1000.0)) * URBAN_ROAD_FACTOR
        for s in raw_stops
        if s.get("driver_shift_m", 0) >= 20
    )
    total_detour_km = round(max(0.0, shift_detour_km), 1)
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
