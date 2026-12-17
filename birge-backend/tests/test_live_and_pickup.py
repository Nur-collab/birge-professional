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


def _passenger_trip_id(driver_trip_id: int, passenger_id: int) -> int:
    db = database.SessionLocal()
    try:
        req = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == driver_trip_id,
                models.TripRequest.requester_id == passenger_id,
                models.TripRequest.status == "accepted",
            )
            .first()
        )
        assert req is not None and req.requester_trip_id is not None
        return req.requester_trip_id
    finally:
        db.close()


def _share_locations(client: TestClient, loc_trip_id: int, tokens: dict[str, str]) -> None:
    for key, lat, lng in (("driver", 42.831, 74.628), ("p1", 42.825, 74.630)):
        resp = client.put(
            f"/trips/{loc_trip_id}/location",
            headers=_headers(tokens[key]),
            json={"lat": lat, "lng": lng},
        )
        assert resp.status_code == 200, resp.text


def test_passenger_completion_clears_live_location_immediately():
    client = TestClient(main.app)

    # Case 1: the passenger finishes their own passenger-side trip.
    trip_id, driver_id, p1_id, tokens = _seed_group_trip()
    _share_locations(client, trip_id, tokens)
    p1_trip_id = _passenger_trip_id(trip_id, p1_id)

    r = client.patch(
        f"/trips/{p1_trip_id}/status",
        headers=_headers(tokens["p1"]),
        json={"status": "completed"},
    )
    assert r.status_code == 200, r.text
    locs = client.get(
        f"/trips/{trip_id}/locations", headers=_headers(tokens["driver"])
    ).json()["locations"]
    assert {loc["user_id"] for loc in locs} == {driver_id}

    # Case 2: the passenger finishes the driver's trip from their side.
    trip_id, driver_id, p1_id, tokens = _seed_group_trip()
    _share_locations(client, trip_id, tokens)

    r = client.patch(
        f"/trips/{trip_id}/status",
        headers=_headers(tokens["p1"]),
        json={"status": "completed"},
    )
    assert r.status_code == 200, r.text
    locs = client.get(
        f"/trips/{trip_id}/locations", headers=_headers(tokens["driver"])
    ).json()["locations"]
    assert {loc["user_id"] for loc in locs} == {driver_id}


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


def test_pickup_plan_keeps_on_route_passenger_at_the_route_stop():
    import asyncio

    origin = (42.8240, 74.6305)
    dest = (42.8757, 74.6131)
    on_route = (
        origin[0] + (dest[0] - origin[0]) * 0.30,
        origin[1] + (dest[1] - origin[1]) * 0.30,
    )
    passengers = [
        {
            "user_id": 1, "name": "На маршруте", "origin": "дорога",
            "lat": on_route[0], "lng": on_route[1],
            "dest_lat": dest[0], "dest_lng": dest[1],
        },
        # ~100 m and ~300 m east of the route; both close enough to share a stop.
        {
            "user_id": 2, "name": "Рядом", "origin": "двор",
            "lat": on_route[0], "lng": on_route[1] + 0.0012,
            "dest_lat": dest[0], "dest_lng": dest[1] + 0.0012,
        },
        {
            "user_id": 3, "name": "Дальше", "origin": "двор",
            "lat": on_route[0], "lng": on_route[1] + 0.0037,
            "dest_lat": dest[0], "dest_lng": dest[1] + 0.0024,
        },
    ]

    plan = asyncio.run(build_pickup_plan(origin, dest, passengers, resolve_labels=False))

    assert plan["mode"] == "single_meeting_point"
    assert len(plan["stops"]) == 1
    stop = plan["stops"][0]
    walks = {p["user_id"]: p["walk_distance_m"] for p in stop["passengers"]}
    # The passenger already standing on the corridor must not be moved away from it.
    assert walks[1] <= 20
    assert walks[3] >= 250
    assert stop["spread_m"] >= 250
    assert plan["dropoff_spread_m"] >= 180
    assert "разброс" in plan["summary"]
    assert "Высадка" in plan["summary"]


def test_pickup_plan_limits_cluster_span_along_route():
    import asyncio

    from geo import haversine_km

    origin = (42.8240, 74.6305)
    dest = (42.8757, 74.6131)
    route_m = haversine_km(origin, dest) * 1000.0

    def point_at(distance_m: float) -> tuple[float, float]:
        ratio = distance_m / route_m
        return (
            origin[0] + (dest[0] - origin[0]) * ratio,
            origin[1] + (dest[1] - origin[1]) * ratio,
        )

    passengers = [
        {
            "user_id": index + 1,
            "name": f"P{index}",
            "lat": point_at(distance_m)[0],
            "lng": point_at(distance_m)[1],
        }
        for index, distance_m in enumerate((0.0, 300.0, 600.0))
    ]

    plan = asyncio.run(build_pickup_plan(origin, dest, passengers, resolve_labels=False))

    # 0 m and 300 m may share a stop (span 300 m); 600 m must not be chained in.
    assert len(plan["stops"]) == 2
    assert sorted(len(stop["passengers"]) for stop in plan["stops"]) == [1, 2]
    assert all(stop["max_walk_m"] <= 200 for stop in plan["stops"])
    for stop in plan["stops"]:
        assert stop["spread_m"] <= 350


def test_pickup_plan_groups_four_close_passengers_into_one_stop():
    import asyncio

    origin = (42.8240, 74.6305)
    dest = (42.8757, 74.6131)
    # Four passengers roughly 100 m apart along the start of the route.
    passengers = [
        {
            "user_id": index,
            "name": f"P{index}",
            "lat": 42.8250 + (index - 1) * 0.0009,
            "lng": 74.6300,
        }
        for index in range(1, 5)
    ]

    plan = asyncio.run(build_pickup_plan(origin, dest, passengers, resolve_labels=False))

    assert len(plan["stops"]) == 1
    assert len(plan["stops"][0]["passengers"]) == 4
    assert plan["stops"][0]["max_walk_m"] <= 250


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


def test_live_locations_redis_mget_batch_path(monkeypatch):
    import json

    class _FakeRedis:
        def __init__(self):
            self.mget_calls = 0
            self.srem_calls = []
            self.data = {
                "birge:live:10:2": json.dumps({"user_id": 2, "lat": 42.825, "lng": 74.63, "updated_at": "2026-11-29T00:00:00+00:00"}),
                "birge:live:10:3": json.dumps({"user_id": 3, "lat": 42.826, "lng": 74.631, "updated_at": "2026-11-29T00:01:00+00:00"}),
            }

        def smembers(self, _key):
            return {"2", "3", "4"}

        def mget(self, keys):
            self.mget_calls += 1
            return [self.data.get(k) for k in keys]

        def srem(self, _key, *values):
            self.srem_calls.extend(values)

    fake = _FakeRedis()
    limiter = type("_StubLimiter", (), {"_get_client": staticmethod(lambda: fake)})()
    monkeypatch.setattr(live_locations, "get_rate_limiter", lambda: limiter)

    items = live_locations.get_live_locations(10)
    assert fake.mget_calls == 1
    assert fake.srem_calls == ["4"]
    assert [i["user_id"] for i in items] == [2, 3]


def test_purge_expired_live_locations_removes_entries_without_read(monkeypatch):
    from types import SimpleNamespace

    live_locations.reset_live_locations()
    clock = [1000.0]
    monkeypatch.setattr(live_locations, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    live_locations.set_live_location(41, 7, name="A", role="driver", lat=42.8, lng=74.6)
    assert live_locations.purge_expired_live_locations() == 0
    clock[0] += live_locations.LIVE_LOCATION_TTL_SECONDS + 1
    # No get_live_locations call: cleanup must still drop the expired entry.
    assert live_locations.purge_expired_live_locations() == 1
    assert live_locations._mem_locations == {}


def test_live_location_writes_purge_expired_entries(monkeypatch):
    from types import SimpleNamespace

    live_locations.reset_live_locations()
    clock = [1000.0]
    monkeypatch.setattr(live_locations, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    live_locations.set_live_location(41, 7, name="A", role="driver", lat=42.8, lng=74.6)
    clock[0] += live_locations.LIVE_LOCATION_TTL_SECONDS + 1
    live_locations.set_live_location(42, 8, name="B", role="passenger", lat=42.9, lng=74.7)
    assert set(live_locations._mem_locations) == {42}
    live_locations.reset_live_locations()


def test_cleanup_stale_trips_purges_expired_live_locations(monkeypatch):
    from types import SimpleNamespace

    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    live_locations.reset_live_locations()
    clock = [1000.0]
    monkeypatch.setattr(live_locations, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    live_locations.set_live_location(987654, 7, name="A", role="driver", lat=42.8, lng=74.6)
    clock[0] += live_locations.LIVE_LOCATION_TTL_SECONDS + 1
    with database.SessionLocal() as db:
        main.cleanup_stale_trips(db)
    assert live_locations._mem_locations == {}


def test_cleanup_stale_trips_clears_live_locations():
    from datetime import datetime, timedelta

    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    live_locations.reset_live_locations()
    today = main.get_bishkek_today_str()
    yesterday = (
        datetime.strptime(today, "%Y-%m-%d") - timedelta(days=1)
    ).strftime("%Y-%m-%d")
    with database.SessionLocal() as db:
        driver = models.User(name="Водитель", phone="+996555770001")
        passenger = models.User(name="Пассажир", phone="+996555770002")
        db.add_all([driver, passenger])
        db.commit()
        db.refresh(driver)
        db.refresh(passenger)

        driver_trip = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=yesterday,
            status="active",
            seats=2,
            seats_taken=1,
        )
        passenger_trip = models.Trip(
            user_id=passenger.id,
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=yesterday,
            status="active",
            seats=1,
        )
        cancelled_search = models.Trip(
            user_id=passenger.id,
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=yesterday,
            status="active",
            seats=1,
        )
        cancelled_driver_trip = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=yesterday,
            status="active",
            seats=2,
            seats_taken=0,
        )
        db.add_all([driver_trip, passenger_trip, cancelled_search, cancelled_driver_trip])
        db.commit()
        for trip in (driver_trip, passenger_trip, cancelled_search, cancelled_driver_trip):
            db.refresh(trip)
        db.add(
            models.TripRequest(
                trip_id=driver_trip.id,
                requester_trip_id=passenger_trip.id,
                requester_id=passenger.id,
                driver_id=driver.id,
                status="accepted",
            )
        )
        db.commit()

        trip_ids = (
            driver_trip.id,
            passenger_trip.id,
            cancelled_search.id,
            cancelled_driver_trip.id,
        )
        live_locations.set_live_location(
            driver_trip.id, driver.id, name="Водитель", role="driver", lat=42.83, lng=74.63
        )
        live_locations.set_live_location(
            cancelled_driver_trip.id,
            driver.id,
            name="Водитель",
            role="driver",
            lat=42.83,
            lng=74.63,
        )
        live_locations.set_live_location(
            driver_trip.id, passenger.id, name="Пассажир", role="passenger", lat=42.82, lng=74.62
        )
        live_locations.set_live_location(
            passenger_trip.id,
            passenger.id,
            name="Пассажир",
            role="passenger",
            lat=42.82,
            lng=74.62,
        )
        live_locations.set_live_location(
            cancelled_search.id,
            passenger.id,
            name="Пассажир",
            role="passenger",
            lat=42.82,
            lng=74.62,
        )

        stats = main.cleanup_stale_trips(db)
        assert stats["completed_driver_trips"] == 1
        assert stats["cancelled_driver_trips"] == 1
        assert stats["cancelled_passenger_trips"] == 1
        for trip_id in trip_ids:
            assert live_locations.get_live_locations(trip_id) == []
        assert live_locations._mem_locations == {}


def test_account_deletion_clears_live_locations_immediately():
    client = TestClient(main.app)

    # Deleting a passenger removes only that passenger's location from the active trip.
    trip_id, driver_id, p1_id, tokens = _seed_group_trip()
    db = database.SessionLocal()
    try:
        trip = db.get(models.Trip, trip_id)
        trip.status = "active"
        db.commit()
    finally:
        db.close()
    _share_locations(client, trip_id, tokens)
    r = client.delete("/users/me", headers=_headers(tokens["p1"]))
    assert r.status_code == 200, r.text
    locs = live_locations.get_live_locations(trip_id)
    assert {loc["user_id"] for loc in locs} == {driver_id}
    assert all(loc["user_id"] != p1_id for loc in locs)

    # Deleting the driver cancels the trip and clears every participant's location.
    trip_id, driver_id, p1_id, tokens = _seed_group_trip()
    db = database.SessionLocal()
    try:
        trip = db.get(models.Trip, trip_id)
        trip.status = "active"
        db.commit()
    finally:
        db.close()
    _share_locations(client, trip_id, tokens)
    r = client.delete("/users/me", headers=_headers(tokens["driver"]))
    assert r.status_code == 200, r.text
    assert live_locations.get_live_locations(trip_id) == []


def test_admin_block_clears_target_live_locations():
    client = TestClient(main.app)
    trip_id, driver_id, p1_id, tokens = _seed_group_trip()
    db = database.SessionLocal()
    try:
        trip = db.get(models.Trip, trip_id)
        trip.status = "active"
        admin = models.User(name="Админ", phone="+996555000001")
        db.add(admin)
        db.commit()
        db.refresh(admin)
        report = models.AbuseReport(
            reporter_id=driver_id,
            target_user_id=p1_id,
            trip_id=trip_id,
            reason="spam",
            status="open",
        )
        db.add(report)
        db.commit()
        db.refresh(report)
        admin_id = admin.id
        report_id = report.id
    finally:
        db.close()

    _share_locations(client, trip_id, tokens)
    admin_token = auth.create_access_token({"sub": str(admin_id), "ver": 0})
    r = client.patch(
        f"/admin/reports/{report_id}",
        headers=_headers(admin_token),
        json={"status": "resolved", "block_target": True},
    )
    assert r.status_code == 200, r.text
    locs = live_locations.get_live_locations(trip_id)
    assert {loc["user_id"] for loc in locs} == {driver_id}
    assert all(loc["user_id"] != p1_id for loc in locs)


def test_pickup_plan_fallbacks_when_requester_trip_id_missing():
    trip_id, _, p1_id, tokens = _seed_group_trip(spread_passengers=False)
    client = TestClient(main.app)

    # Clear requester_trip_id on accepted requests; p1 keeps open passenger trip, p2/p3 cancel trips.
    db = database.SessionLocal()
    try:
        reqs = db.query(models.TripRequest).filter(models.TripRequest.trip_id == trip_id).all()
        other_pax_ids = [req.requester_id for req in reqs if req.requester_id != p1_id]
        for req in reqs:
            req.requester_trip_id = None
        db.query(models.Trip).filter(
            models.Trip.user_id.in_(other_pax_ids),
            models.Trip.role == "passenger",
        ).update({"status": "cancelled"}, synchronize_session=False)
        db.commit()
    finally:
        db.close()

    live_locations.set_live_location(
        trip_id,
        other_pax_ids[0],
        name="Тимур",
        role="passenger",
        lat=42.8252,
        lng=74.6308,
        accuracy_m=10.0,
    )

    r = client.get(f"/trips/{trip_id}/pickup-plan", headers=_headers(tokens["driver"]))
    assert r.status_code == 200, r.text
    plan = r.json()
    collected_ids = {p["user_id"] for stop in plan["stops"] for p in stop["passengers"]}
    assert p1_id in collected_ids  # via open passenger Trip fallback
    assert other_pax_ids[0] in collected_ids  # via live_locations fallback


def test_create_trip_daily_limit_and_find_matches_excludes_past_dates():
    from datetime import datetime, timedelta

    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    today = main.get_bishkek_today_str()
    yesterday = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")

    db = database.SessionLocal()
    try:
        driver = models.User(name="Водитель", phone="+996555880001")
        old_driver = models.User(name="Старый", phone="+996555880002")
        pax = models.User(name="Пассажир", phone="+996555880003")
        db.add_all([driver, old_driver, pax])
        db.commit()
        for u in (driver, old_driver, pax):
            db.refresh(u)

        db.add(
            models.Trip(
                user_id=old_driver.id,
                role="driver",
                origin="мкр. Асанбай",
                destination="ЦУМ (Центр)",
                origin_lat=42.824,
                origin_lng=74.6305,
                dest_lat=42.8757,
                dest_lng=74.6131,
                time="09:00",
                date=yesterday,
                seats=3,
                status="active",
            )
        )
        db.commit()
        old_driver_id = old_driver.id
        drv_id = driver.id
        drv_token = auth.create_access_token({"sub": str(driver.id), "ver": driver.token_version or 0})
        pax_token = auth.create_access_token({"sub": str(pax.id), "ver": pax.token_version or 0})
    finally:
        db.close()

    client = TestClient(main.app)
    base_payload = {
        "role": "driver",
        "origin": "мкр. Асанбай",
        "destination": "ЦУМ (Центр)",
        "origin_lat": 42.824,
        "origin_lng": 74.6305,
        "dest_lat": 42.8757,
        "dest_lng": 74.6131,
        "time": "09:00",
        "date": today,
        "seats": 3,
    }
    for _ in range(3):
        assert client.post("/trips/", headers=_headers(drv_token), json=base_payload).status_code == 200
    r_limit = client.post("/trips/", headers=_headers(drv_token), json=base_payload)
    assert r_limit.status_code == 400
    assert "Daily driver trip limit" in r_limit.json().get("detail", "")

    # Searching matches without explicit date must not return yesterday's stale trip.
    r_matches = client.get(
        "/trips/matches",
        headers=_headers(pax_token),
        params={"role": "passenger", "origin": "мкр. Асанбай", "destination": "ЦУМ (Центр)", "time": "09:00"},
    )
    assert r_matches.status_code == 200, r_matches.text
    matched_users = {m["user_id"] for m in r_matches.json()}
    assert drv_id in matched_users
    assert old_driver_id not in matched_users
    assert all((m.get("date") or today) >= today for m in r_matches.json())


def test_pickup_plan_does_not_merge_far_cross_route_passengers():
    import asyncio

    driver_origin = (42.8748, 74.5936)
    driver_dest = (42.8768, 74.6156)
    # Two passengers at opposite sides of origin (~1000m apart across the line): must stay separate.
    passengers = [
        {
            "user_id": 10,
            "name": "Близко",
            "origin": "Точка 1",
            "destination": "Цель 1",
            "lat": 42.8755,
            "lng": 74.5936,  # ~80 m north
            "dest_lat": 42.8768,
            "dest_lng": 74.6156,
        },
        {
            "user_id": 11,
            "name": "Слева далеко",
            "origin": "Точка 2",
            "destination": "Цель 2",
            "lat": 42.8705,
            "lng": 74.5936,  # ~480 m south
            "dest_lat": 42.8732,
            "dest_lng": 74.6110,  # ~400 m south of route
        },
        {
            "user_id": 12,
            "name": "Справа далеко",
            "origin": "Точка 3",
            "destination": "Цель 3",
            "lat": 42.8805,
            "lng": 74.5936,  # ~630 m north
            "dest_lat": 42.8802,
            "dest_lng": 74.6156,
        },
    ]

    plan = asyncio.run(
        build_pickup_plan(
            driver_origin,
            driver_dest,
            passengers,
            driver_origin_label="Национальный госпиталь",
            driver_dest_label="Парк Панфилова",
            resolve_labels=False,
        )
    )

    assert plan["driver_origin"] == "Национальный госпиталь"
    assert plan["driver_destination"] == "Парк Панфилова"
    assert plan["driver_origin_lat"] is not None
    assert plan["driver_dest_lng"] is not None
    assert len(plan["stops"]) == 3
    assert all(stop["spread_m"] <= 350 for stop in plan["stops"])

    by_uid = {p["user_id"]: p for stop in plan["stops"] for p in stop["passengers"]}
    assert by_uid[10]["origin_lat"] == 42.8755
    assert by_uid[11]["dropoff_lat"] is not None
    assert by_uid[11]["dropoff_walk_m"] >= 300
    assert by_uid[12]["dropoff_label"] == "Парк Панфилова"


def test_pickup_plan_http_returns_coordinates_and_dropoff():
    trip_id, _, p1_id, tokens = _seed_group_trip(spread_passengers=False)
    client = TestClient(main.app)

    r = client.get(f"/trips/{trip_id}/pickup-plan", headers=_headers(tokens["p1"]))
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["driver_origin"] == "мкр. Асанбай"
    assert plan["driver_destination"] == "ЦУМ (Центр)"
    assert plan["driver_origin_lat"] is not None and plan["driver_dest_lat"] is not None
    pax = next(p for s in plan["stops"] for p in s["passengers"] if p["user_id"] == p1_id)
    assert pax["origin_lat"] is not None and pax["origin_lng"] is not None
    assert pax["dest_lat"] is not None and pax["dest_lng"] is not None
    assert pax["dropoff_lat"] is not None and pax["dropoff_label"] is not None


def test_pickup_plan_projects_onto_bent_road_polyline_and_applies_65_35_shift():
    import asyncio

    # L-shaped OSRM route: Chuy (south) -> go north along Abdrahmanova -> turn east onto Jibek Jolu.
    origin = (42.8758, 74.6140)
    corner = (42.8858, 74.6140)
    dest = (42.8858, 74.6260)
    polyline = [origin, corner, dest]

    # Two nearby passengers ~320m east of the vertical road segment near the middle (lat 42.8808).
    passengers = [
        {
            "user_id": 21,
            "name": "П1",
            "lat": 42.8805,
            "lng": 74.6178,
            "dest_lat": 42.8842,
            "dest_lng": 74.6210,
        },
        {
            "user_id": 22,
            "name": "П2",
            "lat": 42.8811,
            "lng": 74.6180,
            "dest_lat": 42.8858,
            "dest_lng": 74.6260,
        },
    ]

    plan = asyncio.run(
        build_pickup_plan(
            origin,
            dest,
            passengers,
            route_geometry=polyline,
            resolve_labels=False,
        )
    )

    assert len(plan["stops"]) == 1
    stop = plan["stops"][0]
    # Road projection must snap onto the vertical street (lng ~74.6140), NOT the diagonal A->B line!
    assert abs(stop["route_lng"] - 74.6140) < 0.0005
    # 65/35 shift: driver deviates ~35% (~110m), leaving ~65% (~205m) walk to passengers.
    assert 70 <= stop["driver_shift_m"] <= 160
    assert all(150 <= p["walk_distance_m"] <= 260 for p in stop["passengers"])

    p1 = next(p for p in stop["passengers"] if p["user_id"] == 21)
    # P1 dropoff projects onto top horizontal Jibek Jolu street (lat ~42.8858, ~180m walk).
    assert abs(p1["dropoff_lat"] - 42.8858) < 0.0005
    assert 130 <= p1["dropoff_walk_m"] <= 230
