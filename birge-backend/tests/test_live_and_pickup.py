"""Tests for opt-in trip live locations and ~350m pickup clustering / route planner."""
from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "sqlite:///./_test_birge.db"
os.environ["RENDER_EXTERNAL_URL"] = ""
os.environ["ENVIRONMENT"] = "test"
os.environ["ADMIN_PHONES"] = "+996555000001"

from fastapi.testclient import TestClient

import auth
import database
import live_locations
import main
import models
from pickup_planner import build_pickup_plan


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_group_trip(spread_passengers: bool = False):
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    live_locations.reset_live_locations()

    today = main.get_bishkek_today_str()
    db = database.SessionLocal()
    try:
        driver = models.User(name="Водитель", phone="+996555660001")
        p1 = models.User(name="Алия", phone="+996555660002")
        p2 = models.User(name="Тимур", phone="+996555660003")
        p3 = models.User(name="Данияр", phone="+996555660004")
        stranger = models.User(name="Гость", phone="+996555660005")
        db.add_all([driver, p1, p2, p3, stranger])
        db.commit()
        for u in (driver, p1, p2, p3, stranger):
            db.refresh(u)

        drv_trip = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            origin_lat=42.8240,
            origin_lng=74.6305,
            dest_lat=42.8757,
            dest_lng=74.6131,
            time="08:30",
            date=today,
            seats=4,
            seats_taken=3,
            status="in_progress",
        )
        db.add(drv_trip)
        db.commit()
        db.refresh(drv_trip)

        # Nearby cluster (~120-200m apart in Asanbay) vs spread along corridor.
        coords = (
            [
                (42.8250, 74.6300, "Асанбай 1"),
                (42.8450, 74.6230, "Орто-Сай"),
                (42.8645, 74.6165, "Байтик Баатыра"),
            ]
            if spread_passengers
            else [
                (42.8248, 74.6300, "Асанбай д.1"),
                (42.8255, 74.6310, "Асанбай д.5"),
                (42.8242, 74.6312, "Асанбай д.9"),
            ]
        )
        pax_trips = []
        for idx, (user, (lat, lng, label)) in enumerate(zip((p1, p2, p3), coords, strict=True), start=1):
            t = models.Trip(
                user_id=user.id,
                role="passenger",
                origin=label,
                destination="ЦУМ (Центр)",
                origin_lat=lat,
                origin_lng=lng,
                dest_lat=42.8757,
                dest_lng=74.6131,
                time="08:30",
                date=today,
                seats=1,
                status="matched",
            )
            db.add(t)
            db.commit()
            db.refresh(t)
            pax_trips.append(t)
            db.add(
                models.TripRequest(
                    trip_id=drv_trip.id,
                    requester_trip_id=t.id,
                    requester_id=user.id,
                    driver_id=driver.id,
                    status="accepted",
                    created_at=f"2026-11-29T08:0{idx}",
                )
            )
        db.commit()

        tokens = {
            "driver": auth.create_access_token({"sub": str(driver.id), "ver": 0}),
            "p1": auth.create_access_token({"sub": str(p1.id), "ver": 0}),
            "stranger": auth.create_access_token({"sub": str(stranger.id), "ver": 0}),
        }
        return drv_trip.id, driver.id, p1.id, tokens
    finally:
        db.close()


def test_live_locations_are_participant_only_and_cleared_on_finish():
    trip_id, driver_id, p1_id, tokens = _seed_group_trip()
    client = TestClient(main.app)

    # Non-participant cannot read or push live locations.
    assert client.get(f"/trips/{trip_id}/locations", headers=_headers(tokens["stranger"])).status_code == 403
    assert client.put(
        f"/trips/{trip_id}/location",
        headers=_headers(tokens["stranger"]),
        json={"lat": 42.85, "lng": 74.62},
    ).status_code == 403

    # Driver and passenger share opt-in coordinates.
    r_drv = client.put(
        f"/trips/{trip_id}/location",
        headers=_headers(tokens["driver"]),
        json={"lat": 42.831, "lng": 74.628, "accuracy_m": 12.0},
    )
    assert r_drv.status_code == 200, r_drv.text

    r_p1 = client.put(
        f"/trips/{trip_id}/location",
        headers=_headers(tokens["p1"]),
        json={"lat": 42.825, "lng": 74.630},
    )
    assert r_p1.status_code == 200
    locs = r_p1.json()["locations"]
    assert {loc["user_id"]: loc["role"] for loc in locs} == {
        driver_id: "driver",
        p1_id: "passenger",
    }

    # Turning off clears only that participant.
    assert client.delete(f"/trips/{trip_id}/location", headers=_headers(tokens["p1"])).status_code == 200
    locs_after = client.get(f"/trips/{trip_id}/locations", headers=_headers(tokens["driver"])).json()["locations"]
    assert [loc["user_id"] for loc in locs_after] == [driver_id]

    # Completing the trip wipes all remaining ephemeral coordinates.
    assert client.patch(
        f"/trips/{trip_id}/status",
        headers=_headers(tokens["driver"]),
        json={"status": "completed"},
    ).status_code == 200
    locs_finished = client.get(f"/trips/{trip_id}/locations", headers=_headers(tokens["driver"])).json()["locations"]
    assert locs_finished == []


def test_pickup_plan_clusters_nearby_passengers_into_one_meeting_point():
    trip_id, _, _, tokens = _seed_group_trip(spread_passengers=False)
    client = TestClient(main.app)

    r = client.get(f"/trips/{trip_id}/pickup-plan", headers=_headers(tokens["driver"]))
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["mode"] == "single_meeting_point"
    assert len(plan["stops"]) == 1
    stop = plan["stops"][0]
    assert len(stop["passengers"]) == 3
    assert all(p["walk_distance_m"] <= 350 for p in stop["passengers"])


def test_pickup_plan_orders_spread_passengers_along_driver_route():
    trip_id, _, _, tokens = _seed_group_trip(spread_passengers=True)
    client = TestClient(main.app)

    r = client.get(f"/trips/{trip_id}/pickup-plan", headers=_headers(tokens["p1"]))
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["mode"] == "ordered_stops"
    assert len(plan["stops"]) == 3
    t_values = [stop["t_along_route"] for stop in plan["stops"]]
    assert t_values == sorted(t_values)


def test_build_pickup_plan_handles_empty_passengers():
    import asyncio

    plan = asyncio.run(build_pickup_plan((42.824, 74.6305), (42.8757, 74.6131), [], resolve_labels=False))
    assert plan["mode"] == "empty"
    assert plan["stops"] == []
