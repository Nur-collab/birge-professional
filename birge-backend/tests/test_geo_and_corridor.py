"""Unit and HTTP tests for free geocoding, TTL cache, corridor matching, and ETA."""
from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "sqlite:///./_test_birge.db"
os.environ["RENDER_EXTERNAL_URL"] = ""
os.environ["ENVIRONMENT"] = "test"
os.environ["ADMIN_PHONES"] = "+996555000001"

from fastapi.testclient import TestClient

import auth
import database
import geo
import main
import models
from rate_limit import get_rate_limiter


def _setup_users():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    geo.reset_geo_cache()
    get_rate_limiter().reset_memory()

    db = database.SessionLocal()
    try:
        driver = models.User(name="Driver Geo", phone="+996555110001", car_plate="01KG999ABC")
        passenger = models.User(name="Passenger Geo", phone="+996555110002")
        db.add_all([driver, passenger])
        db.commit()
        db.refresh(driver)
        db.refresh(passenger)
        driver_token = auth.create_access_token(
            {"sub": str(driver.id), "ver": driver.token_version or 0}
        )
        passenger_token = auth.create_access_token(
            {"sub": str(passenger.id), "ver": passenger.token_version or 0}
        )
        return driver.id, driver_token, passenger.id, passenger_token
    finally:
        db.close()


def test_corridor_matching_directional_and_off_corridor():
    matched, m_type, detour = geo.evaluate_trip_match(
        searcher_role="passenger",
        searcher_origin="Орто-Сайский рынок",
        searcher_dest="ВЕФА Центр",
        candidate_origin="мкр. Асанбай",
        candidate_dest="ЦУМ (Центр)",
    )
    assert matched is True
    assert m_type == "corridor"
    assert detour is not None and detour <= 2.0

    # Opposite direction must not match along corridor.
    rev_matched, _, _ = geo.evaluate_trip_match(
        searcher_role="passenger",
        searcher_origin="ВЕФА Центр",
        searcher_dest="Орто-Сайский рынок",
        candidate_origin="мкр. Асанбай",
        candidate_dest="ЦУМ (Центр)",
    )
    assert rev_matched is False

    # Off-corridor route must not match.
    off_matched, _, _ = geo.evaluate_trip_match(
        searcher_role="passenger",
        searcher_origin="Аэропорт Манас",
        searcher_dest="Рынок Дордой",
        candidate_origin="мкр. Асанбай",
        candidate_dest="ЦУМ (Центр)",
    )
    assert off_matched is False


def test_trip_coordinates_and_corridor_matches_http():
    _, driver_token, _, passenger_token = _setup_users()
    client = TestClient(main.app)

    today = main.get_bishkek_today_str()
    r1 = client.post(
        "/trips/",
        headers={"Authorization": f"Bearer {driver_token}"},
        json={
            "role": "driver",
            "origin": "мкр. Асанбай",
            "destination": "ЦУМ (Центр)",
            "time": "09:00",
            "date": today,
            "seats": 3,
            "price_per_seat": 100,
        },
    )
    assert r1.status_code == 200, r1.text
    created = r1.json()
    assert created["origin_lat"] is not None
    assert created["dest_lat"] is not None

    # Passenger travelling along driver corridor (Orto-Sai -> Vefa) finds driver.
    r_matches = client.get(
        "/trips/matches",
        headers={"Authorization": f"Bearer {passenger_token}"},
        params={
            "role": "passenger",
            "origin": "Орто-Сайский рынок",
            "destination": "ВЕФА Центр",
            "time": "09:10",
            "date": today,
        },
    )
    assert r_matches.status_code == 200, r_matches.text
    rows = r_matches.json()
    assert len(rows) == 1
    assert rows[0]["id"] == created["id"]
    assert rows[0]["match_type"] == "corridor"
    assert rows[0]["distance_km"] is not None and rows[0]["distance_km"] > 0
    assert rows[0]["eta_minutes"] is not None and rows[0]["eta_minutes"] >= 3
    assert rows[0]["user"]["car_plate"] is None


def test_geocode_reverse_and_route_preview_endpoints(monkeypatch):
    _, _, _, passenger_token = _setup_users()
    client = TestClient(main.app)

    # Local hub geocode needs zero external network calls.
    r_local = client.get(
        "/trips/geocode",
        headers={"Authorization": f"Bearer {passenger_token}"},
        params={"q": "Асанб"},
    )
    assert r_local.status_code == 200
    assert any("Асанбай" in item["label"] for item in r_local.json())

    # Photon mock + TTL cache reuse check.
    calls = {"photon": 0}

    async def fake_photon(query: str, limit: int = 5):
        calls["photon"] += 1
        return [{"label": "ул. Киевская, 120", "lat": 42.8752, "lng": 74.6011, "source": "photon"}]

    monkeypatch.setattr(geo, "_fetch_photon", fake_photon)
    r_fwd1 = client.get(
        "/trips/geocode",
        headers={"Authorization": f"Bearer {passenger_token}"},
        params={"q": "Киевская 120", "limit": 3},
    )
    r_fwd2 = client.get(
        "/trips/geocode",
        headers={"Authorization": f"Bearer {passenger_token}"},
        params={"q": "Киевская 120", "limit": 3},
    )
    assert r_fwd1.status_code == 200
    assert r_fwd1.json()[0]["label"] == "ул. Киевская, 120"
    assert r_fwd2.json()[0]["label"] == "ул. Киевская, 120"
    assert calls["photon"] == 1

    # Reverse geocode offline nearest-hub fallback.
    r_rev = client.get(
        "/trips/reverse-geocode",
        headers={"Authorization": f"Bearer {passenger_token}"},
        params={"lat": 42.8760, "lng": 74.6140},
    )
    assert r_rev.status_code == 200
    assert "ЦУМ" in r_rev.json()["label"]

    # Route preview fallback + mocked OSRM response.
    r_route_fb = client.get(
        "/trips/route-preview",
        headers={"Authorization": f"Bearer {passenger_token}"},
        params={"origin": "мкр. Асанбай", "destination": "ЦУМ (Центр)"},
    )
    assert r_route_fb.status_code == 200
    rb = r_route_fb.json()
    assert rb["source"] == "haversine_fallback"
    assert len(rb["geometry"]) == 2
    assert rb["eta_minutes"] >= 3

    async def fake_osrm(from_coords, to_coords):
        return {
            "distance_km": 7.4,
            "eta_minutes": 18,
            "geometry": [
                [from_coords[0], from_coords[1]],
                [42.85, 74.61],
                [to_coords[0], to_coords[1]],
            ],
            "source": "osrm",
        }

    geo.reset_geo_cache()
    monkeypatch.setattr(geo, "_fetch_osrm_route", fake_osrm)
    r_route_osrm = client.get(
        "/trips/route-preview",
        headers={"Authorization": f"Bearer {passenger_token}"},
        params={"origin": "мкр. Асанбай", "destination": "ЦУМ (Центр)"},
    )
    assert r_route_osrm.status_code == 200
    ro = r_route_osrm.json()
    assert ro["source"] == "osrm"
    assert ro["distance_km"] == 7.4
    assert ro["eta_minutes"] == 18
    assert len(ro["geometry"]) == 3


def test_route_preview_geocodes_custom_street_without_coords(monkeypatch):
    _, _, _, passenger_token = _setup_users()
    client = TestClient(main.app)
    geo.reset_geo_cache()

    async def fake_photon(query: str, limit: int = 5):
        if "ахунбаева" in query.lower():
            return [{"label": "ул. Ахунбаева, 100", "lat": 42.84288, "lng": 74.60088, "source": "photon"}]
        return []

    monkeypatch.setattr(geo, "_fetch_photon", fake_photon)
    r = client.get(
        "/trips/route-preview",
        headers={"Authorization": f"Bearer {passenger_token}"},
        params={"origin": "ул. Ахунбаева, 100", "destination": "ЦУМ (Центр)"},
    )
    assert r.status_code == 200
    data = r.json()
    assert abs(data["origin_lat"] - 42.84288) < 1e-4
    assert abs(data["origin_lng"] - 74.60088) < 1e-4
    # Cached exact label should now resolve synchronously for create_trip/find_matches too.
    assert geo.resolve_coords("ул. Ахунбаева, 100") == (42.84288, 74.60088)


def test_reverse_geocode_preserves_building_and_falls_back_to_photon(monkeypatch):
    import asyncio

    # Format exact house + POI / quarter from Nominatim JSON.
    assert geo._format_nominatim_reverse({
        "name": "ТРК Asia Mall",
        "address": {"road": "проспект Чингиза Айтматова", "house_number": "3"},
    }) == "ТРК Asia Mall (проспект Чингиза Айтматова, 3)"

    assert geo._format_nominatim_reverse({
        "address": {"quarter": "3-й микрорайон", "house_number": "14"},
    }) == "3-й микрорайон, 14"

    geo.reset_geo_cache()

    async def fail_nominatim(_lat: float, _lng: float):
        raise RuntimeError("nominatim rate limit")

    async def ok_photon(_lat: float, _lng: float):
        return "ул. Байтик Баатыра, 55"

    monkeypatch.setattr(geo, "_fetch_nominatim_reverse", fail_nominatim)
    monkeypatch.setattr(geo, "_fetch_photon_reverse", ok_photon)

    res = asyncio.run(geo.reverse_geocode(42.8412, 74.6095))
    assert res["source"] == "photon"
    assert res["label"] == "ул. Байтик Баатыра, 55"


def test_short_urban_route_uses_adaptive_corridor():
    # ~1.8 km center route (National Hospital -> Panfilov Park)
    drv_o = (42.8748, 74.5936)
    drv_d = (42.8768, 74.6156)

    # 1.1 km north of the short route must NOT match even though base corridor is 2.0 km.
    far_ok, _, _ = geo.evaluate_trip_match(
        searcher_role="passenger",
        searcher_origin="Далеко старт",
        searcher_dest="Далеко финиш",
        candidate_origin="Национальный госпиталь",
        candidate_dest="Парк Панфилова",
        searcher_origin_coords=(42.8848, 74.5936),
        searcher_dest_coords=(42.8868, 74.6156),
        candidate_origin_coords=drv_o,
        candidate_dest_coords=drv_d,
    )
    assert far_ok is False

    # 350 m from the route DOES match and reports small detour.
    near_ok, match_type, detour = geo.evaluate_trip_match(
        searcher_role="passenger",
        searcher_origin="Рядом старт",
        searcher_dest="Рядом финиш",
        candidate_origin="Национальный госпиталь",
        candidate_dest="Парк Панфилова",
        searcher_origin_coords=(42.8778, 74.5936),
        searcher_dest_coords=(42.8798, 74.6156),
        candidate_origin_coords=drv_o,
        candidate_dest_coords=drv_d,
    )
    assert near_ok is True
    assert match_type in ("exact", "corridor")
    assert detour is not None and detour <= 0.65


def test_trip_request_rejects_far_passenger_and_exposes_fit_metrics():
    _, driver_token, _, passenger_token = _setup_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    r_drv = client.post(
        "/trips/",
        headers={"Authorization": f"Bearer {driver_token}"},
        json={
            "role": "driver",
            "origin": "Национальный госпиталь",
            "destination": "Парк Панфилова",
            "origin_lat": 42.8748,
            "origin_lng": 74.5936,
            "dest_lat": 42.8768,
            "dest_lng": 74.6156,
            "time": "09:15",
            "date": today,
            "seats": 3,
        },
    )
    assert r_drv.status_code == 200, r_drv.text
    drv_trip_id = r_drv.json()["id"]

    # Passenger far off-route (1.2 km north) cannot book this short ride.
    r_far_pax = client.post(
        "/trips/",
        headers={"Authorization": f"Bearer {passenger_token}"},
        json={
            "role": "passenger",
            "origin": "Дальняя улица",
            "destination": "Дальний финиш",
            "origin_lat": 42.8856,
            "origin_lng": 74.5936,
            "dest_lat": 42.8876,
            "dest_lng": 74.6156,
            "time": "09:15",
            "date": today,
            "seats": 1,
        },
    )
    assert r_far_pax.status_code == 200, r_far_pax.text
    r_far_req = client.post(
        "/trip-requests/",
        headers={"Authorization": f"Bearer {passenger_token}"},
        json={"trip_id": drv_trip_id, "requester_trip_id": r_far_pax.json()["id"]},
    )
    assert r_far_req.status_code == 400

    # Nearby passenger (~330 m) succeeds and exposes honest route + fit metrics to the driver.
    r_near_pax = client.post(
        "/trips/",
        headers={"Authorization": f"Bearer {passenger_token}"},
        json={
            "role": "passenger",
            "origin": "ул. Токтогула, 210",
            "destination": "пр. Чуй, 140",
            "origin_lat": 42.8718,
            "origin_lng": 74.5940,
            "dest_lat": 42.8765,
            "dest_lng": 74.6140,
            "time": "09:15",
            "date": today,
            "seats": 2,
        },
    )
    assert r_near_pax.status_code == 200, r_near_pax.text
    r_ok_req = client.post(
        "/trip-requests/",
        headers={"Authorization": f"Bearer {passenger_token}"},
        json={"trip_id": drv_trip_id, "requester_trip_id": r_near_pax.json()["id"]},
    )
    assert r_ok_req.status_code == 200, r_ok_req.text

    r_inc = client.get("/trip-requests/incoming/", headers={"Authorization": f"Bearer {driver_token}"})
    assert r_inc.status_code == 200, r_inc.text
    items = r_inc.json()
    assert len(items) == 1
    assert items[0]["passenger_origin"] == "ул. Токтогула, 210"
    assert items[0]["passenger_destination"] == "пр. Чуй, 140"
    assert items[0]["seats_needed"] == 2
    assert 200 <= items[0]["pickup_distance_m"] <= 450
    assert items[0]["dropoff_distance_m"] is not None
