#!/usr/bin/env python
"""Verify the curated place catalog against OpenStreetMap.

Offline checks (no network):
    python scripts/verify_places.py

Online checks (reverse + forward geocoding through Nominatim, ~1 request/sec):
    python scripts/verify_places.py --online

Exit code is 1 when at least one place fails the distance check, so the
script can be used in CI or before a release.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import places  # noqa: E402

NOMINATIM = "https://nominatim.openstreetmap.org"
USER_AGENT = "BirgeCarpool/1.0 (+https://birge.app)"
REQUEST_PAUSE_SECONDS = 1.1
TIMEOUT_SECONDS = 20.0

# Maximum allowed distance between catalog coordinates and the top OSM search hit.
DISTANCE_LIMITS_M: dict[str, int] = {
    "center": 600,
    "districts": 1200,
    "markets": 600,
    "education": 600,
    "health": 600,
    "parks": 600,
    "chuy": 3000,
}
# "Центр (Бишкек)" is an area, not a building.
AREA_IDS = {"center"}
# Reverse geocoding returns a street for POIs, so only districts/settlements
# are expected to have their own name in the reverse address.
NAME_CHECK_CATEGORIES = {"districts", "chuy"}


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat = p2 - p1
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlng / 2) ** 2
    return radius * 2 * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})


def _get(client: httpx.Client, path: str, params: dict[str, Any]) -> Any:
    response = client.get(f"{NOMINATIM}{path}", params=params)
    response.raise_for_status()
    time.sleep(REQUEST_PAUSE_SECONDS)
    return response.json()


def reverse_place(client: httpx.Client, place: places.Place) -> dict[str, Any]:
    data = _get(
        client,
        "/reverse",
        {
            "lat": place.lat,
            "lon": place.lng,
            "format": "jsonv2",
            "accept-language": "ru",
            "zoom": 16,
        },
    )
    return data.get("address") or {}


def forward_place(client: httpx.Client, place: places.Place) -> dict[str, Any] | None:
    query = place.name if place.city != "Бишкек" else f"{place.name}, Бишкек"
    rows = _get(
        client,
        "/search",
        {
            "q": query,
            "format": "jsonv2",
            "limit": 1,
            "accept-language": "ru",
            "countrycodes": "kg",
        },
    )
    if not rows:
        return None
    row = rows[0]
    try:
        return {
            "lat": float(row["lat"]),
            "lng": float(row["lon"]),
            "label": str(row.get("display_name") or "")[:140],
            "type": row.get("type"),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _stop_words() -> set[str]:
    return {
        "жилмассив", "микрорайон", "мкр", "жк", "рынок", "трк", "тц",
        "площадь", "центр", "бишкек", "скорую", "скорая",
    }


def _tokens(value: str) -> list[str]:
    stop = _stop_words()
    return [
        token
        for token in places.normalize_place(value).split()
        if (len(token) >= 3 or token.isdigit()) and token not in stop
    ]


def _address_text(address: dict[str, Any]) -> str:
    keys = ("road", "pedestrian", "suburb", "neighbourhood", "quarter", "city_district", "city", "town", "village")
    return " ".join(str(address.get(key) or "") for key in keys)


def _city_ok(place: places.Place, address: dict[str, Any]) -> bool:
    if place.city == "Бишкек":
        return "бишкек" in places.normalize_place(_address_text(address))
    country = str(address.get("country_code") or "kg").lower()
    if country != "kg":
        return False
    return bool(
        address.get("state")
        or address.get("county")
        or address.get("town")
        or address.get("city")
        or address.get("village")
    )


def _label_matches(place: places.Place, label: str) -> bool:
    label_norm = places.normalize_place(label)
    tokens = _tokens(place.name)
    return not tokens or any(token in label_norm for token in tokens)


def check_online(client: httpx.Client, place: places.Place) -> dict[str, Any]:
    limit = DISTANCE_LIMITS_M.get(place.category, 1000)
    if place.id in AREA_IDS:
        limit = max(limit, 4000)

    address = reverse_place(client, place)
    hit = forward_place(client, place)
    distance = None if hit is None else haversine_m(place.lat, place.lng, hit["lat"], hit["lng"])
    reverse_label = _address_text(address)
    reverse_name_ok = (
        _label_matches(place, reverse_label) if place.category in NAME_CHECK_CATEGORIES else True
    )
    forward_name_ok = hit is not None and _label_matches(place, hit["label"])

    status = "OK"
    notes: list[str] = []
    if not _city_ok(place, address):
        status = "FAIL"
        notes.append("reverse address is outside expected city")

    if place.id not in AREA_IDS:
        # A same-named OSM object far away is evidence of wrong coordinates only
        # when the point itself is not already in the expected neighborhood.
        if distance is not None and distance > limit and forward_name_ok and not reverse_name_ok:
            status = "FAIL"
            notes.append(f"{distance:.0f} m > {limit} m")
        elif hit is None:
            if status == "OK":
                status = "WARN"
            notes.append("no forward result")
        elif distance is not None and distance > limit and reverse_name_ok:
            notes.append("forward search matched another object")

    if hit is not None and not forward_name_ok and "OSM label differs" not in notes:
        if status == "OK":
            status = "WARN"
        notes.append("OSM label differs")
    if not reverse_name_ok and place.id not in AREA_IDS and "reverse label differs" not in notes:
        if status == "OK" and hit is not None and forward_name_ok:
            status = "WARN"
        notes.append("reverse label differs")

    return {
        "id": place.id,
        "name": place.name,
        "status": status,
        "distance_m": None if distance is None else round(distance),
        "limit_m": limit,
        "osm_label": hit["label"] if hit else "",
        "reverse_label": reverse_label[:120],
        "reverse_city": address.get("city") or address.get("town") or address.get("village") or "",
        "notes": notes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="also query Nominatim")
    parser.add_argument("--only", action="append", default=[], help="limit to place ids")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()

    structural = places.validate_catalog()
    selected = [place for place in places.PLACES if not args.only or place.id in args.only]
    unknown = sorted(set(args.only) - {place.id for place in places.PLACES})

    report: list[dict[str, Any]] = []
    failures = 0
    if structural:
        failures += len(structural)
        for error in structural:
            report.append({"id": "-", "name": "catalog", "status": "FAIL", "notes": [error]})
    if unknown:
        failures += len(unknown)
        for place_id in unknown:
            report.append({"id": place_id, "name": "-", "status": "FAIL", "notes": ["unknown id"]})

    if args.online:
        with _client() as client:
            for index, place in enumerate(selected, start=1):
                row = check_online(client, place)
                report.append(row)
                if row["status"] == "FAIL":
                    failures += 1
                if not args.json:
                    distance = "-" if row["distance_m"] is None else f"{row['distance_m']}m"
                    note = "; ".join(row["notes"])
                    print(
                        f"[{index:>2}/{len(selected)}] {row['status']:<4} {place.id:<18} "
                        f"{distance:>7}  {place.name}  | {row['reverse_label'][:50]}  {note}",
                        flush=True,
                    )
    elif not args.json:
        for place in selected:
            print(f"OK   {place.id:<18} {place.lat:.5f},{place.lng:.5f}  {place.name}")

    if args.json:
        print(json.dumps({"failures": failures, "rows": report}, ensure_ascii=False, indent=2))
    else:
        print(f"\nChecked {len(selected)} place(s); failures: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
