"""Regression tests for the 2026-12-11 audit findings."""
import asyncio
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

import auth
import auth_delivery
import database
import main
import models
import routers.auth as auth_router
import routers.trips as trips_router
from rate_limit import (
    RATE_LIMIT_UNAVAILABLE_DETAIL,
    RateLimiter,
    RateLimitUnavailableError,
    get_rate_limiter,
)


@pytest.fixture()
def client():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    get_rate_limiter().reset_memory()
    test_client = TestClient(main.app)
    try:
        yield test_client
    finally:
        test_client.close()


@pytest.fixture()
def db():
    session = database.SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _user(db, phone: str, name: str = "Тест") -> models.User:
    user = models.User(name=name, phone=phone, is_verified=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _headers(user: models.User) -> dict:
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': str(user.id)})}"}


def test_new_account_avatar_does_not_embed_phone(client, db, monkeypatch):
    captured = {}

    async def deliver(phone, digits, code, session):
        captured["code"] = code
        return True, "test"

    monkeypatch.setattr(auth_delivery, "deliver_otp_code", deliver)

    sent = client.post("/auth/send-code", json={"phone": "+996555123456"})
    assert sent.status_code == 200, sent.text

    verified = client.post(
        "/auth/verify-code",
        json={"phone": "+996555123456", "code": captured["code"]},
    )
    assert verified.status_code == 200, verified.text

    db.expire_all()
    user = db.query(models.User).filter(models.User.phone == "+996555123456").one()
    assert not user.photo
    assert "pravatar.cc" not in (user.photo or "")


def test_future_scheduled_trip_cannot_start_or_complete(client, db):
    driver = _user(db, "+996555123457", "Водитель")
    created = client.post(
        "/trips/",
        headers=_headers(driver),
        json={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "09:00",
            "date": "2099-01-01",
            "seats": 3,
        },
    )
    assert created.status_code == 200, created.text
    trip_id = created.json()["id"]

    started = client.patch(
        f"/trips/{trip_id}/status",
        headers=_headers(driver),
        json={"status": "in_progress"},
    )
    assert started.status_code == 409, started.text

    completed = client.patch(
        f"/trips/{trip_id}/status",
        headers=_headers(driver),
        json={"status": "completed"},
    )
    assert completed.status_code == 409, completed.text

    db.expire_all()
    assert db.get(models.Trip, trip_id).status == "scheduled"


def test_past_trip_creation_is_rejected(client, db):
    driver = _user(db, "+996555123458", "Водитель")
    yesterday = (date.today() - timedelta(days=1)).isoformat()

    response = client.post(
        "/trips/",
        headers=_headers(driver),
        json={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "09:00",
            "date": yesterday,
            "seats": 3,
        },
    )
    assert response.status_code == 400, response.text
    assert db.query(models.Trip).count() == 0


def test_request_rejects_mismatched_trip_date(client, db):
    driver = _user(db, "+996555123459", "Водитель")
    passenger = _user(db, "+996555123460", "Пассажир")
    today = date.fromisoformat(main.get_bishkek_today_str())
    tomorrow = (today + timedelta(days=1)).isoformat()

    driver_trip = client.post(
        "/trips/",
        headers=_headers(driver),
        json={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:15",
            "date": today.isoformat(),
            "seats": 3,
        },
    )
    assert driver_trip.status_code == 200, driver_trip.text

    passenger_trip = client.post(
        "/trips/",
        headers=_headers(passenger),
        json={
            "role": "passenger",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:15",
            "date": tomorrow,
            "seats": 1,
        },
    )
    assert passenger_trip.status_code == 200, passenger_trip.text

    response = client.post(
        "/trip-requests/",
        headers=_headers(passenger),
        json={
            "trip_id": driver_trip.json()["id"],
            "requester_trip_id": passenger_trip.json()["id"],
        },
    )
    assert response.status_code == 400, response.text
    assert "Дата" in response.json()["detail"]

    # A stale row inserted outside the API must not be accepted either.
    stale = models.TripRequest(
        trip_id=driver_trip.json()["id"],
        requester_trip_id=passenger_trip.json()["id"],
        requester_id=passenger.id,
        driver_id=driver.id,
        status="pending",
    )
    db.add(stale)
    db.commit()
    db.refresh(stale)

    accepted = client.patch(
        f"/trip-requests/{stale.id}",
        headers=_headers(driver),
        json={"status": "accepted"},
    )
    assert accepted.status_code == 409, accepted.text
    db.expire_all()
    assert db.get(models.TripRequest, stale.id).status == "pending"

    declined = client.patch(
        f"/trip-requests/{stale.id}",
        headers=_headers(driver),
        json={"status": "declined"},
    )
    assert declined.status_code == 200, declined.text
    db.expire_all()
    assert db.get(models.TripRequest, stale.id).status == "declined"


def test_request_rejects_time_mismatch_and_missing_requester_trip(client, db):
    driver = _user(db, "+996555123462", "Водитель Время")
    pax_ok = _user(db, "+996555123463", "Пассажир 30")
    pax_late = _user(db, "+996555123464", "Пассажир 31")
    today = main.get_bishkek_today_str()

    driver_trip = client.post(
        "/trips/",
        headers=_headers(driver),
        json={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:15",
            "date": today,
            "seats": 3,
        },
    )
    assert driver_trip.status_code == 200, driver_trip.text
    driver_trip_id = driver_trip.json()["id"]

    pax_ok_trip = client.post(
        "/trips/",
        headers=_headers(pax_ok),
        json={
            "role": "passenger",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:45",
            "date": today,
            "seats": 1,
        },
    )
    assert pax_ok_trip.status_code == 200, pax_ok_trip.text

    pax_late_trip = client.post(
        "/trips/",
        headers=_headers(pax_late),
        json={
            "role": "passenger",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:46",
            "date": today,
            "seats": 1,
        },
    )
    assert pax_late_trip.status_code == 200, pax_late_trip.text

    missing = client.post(
        "/trip-requests/",
        headers=_headers(pax_ok),
        json={"trip_id": driver_trip_id},
    )
    assert missing.status_code == 400, missing.text

    ok = client.post(
        "/trip-requests/",
        headers=_headers(pax_ok),
        json={"trip_id": driver_trip_id, "requester_trip_id": pax_ok_trip.json()["id"]},
    )
    assert ok.status_code == 200, ok.text

    late = client.post(
        "/trip-requests/",
        headers=_headers(pax_late),
        json={"trip_id": driver_trip_id, "requester_trip_id": pax_late_trip.json()["id"]},
    )
    assert late.status_code == 400, late.text
    assert "Время" in late.json()["detail"]

    legacy_driver_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        date=None,
        seats=3,
        status="active",
    )
    past_pax_trip = models.Trip(
        user_id=pax_ok.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        date=(date.fromisoformat(today) - timedelta(days=1)).isoformat(),
        seats=1,
        status="active",
    )
    db.add_all([legacy_driver_trip, past_pax_trip])
    db.commit()
    db.refresh(legacy_driver_trip)
    db.refresh(past_pax_trip)
    past = client.post(
        "/trip-requests/",
        headers=_headers(pax_ok),
        json={
            "trip_id": legacy_driver_trip.id,
            "requester_trip_id": past_pax_trip.id,
        },
    )
    assert past.status_code == 400, past.text
    assert "прошлом" in past.json()["detail"]


def test_accept_rejects_stale_time_or_route_mismatch(client, db):
    driver = _user(db, "+996555123465", "Водитель Принятие")
    pax_late = _user(db, "+996555123466", "Пассажир Время")
    pax_far = _user(db, "+996555123467", "Пассажир Маршрут")
    pax_foreign = _user(db, "+996555123470", "Чужой пассажир")
    today = main.get_bishkek_today_str()

    driver_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        date=today,
        seats=3,
        seats_taken=0,
        status="active",
    )
    late_trip = models.Trip(
        user_id=pax_late.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:46",
        date=today,
        seats=1,
        status="active",
    )
    far_trip = models.Trip(
        user_id=pax_far.id,
        role="passenger",
        origin="Кара-Балта",
        destination="Ош",
        time="08:15",
        date=today,
        seats=1,
        status="active",
    )
    db.add_all([driver_trip, late_trip, far_trip])
    db.flush()
    late_req = models.TripRequest(
        trip_id=driver_trip.id,
        requester_trip_id=late_trip.id,
        requester_id=pax_late.id,
        driver_id=driver.id,
        status="pending",
    )
    far_req = models.TripRequest(
        trip_id=driver_trip.id,
        requester_trip_id=far_trip.id,
        requester_id=pax_far.id,
        driver_id=driver.id,
        status="pending",
    )
    foreign_req = models.TripRequest(
        trip_id=driver_trip.id,
        requester_trip_id=late_trip.id,
        requester_id=pax_foreign.id,
        driver_id=driver.id,
        status="pending",
    )
    db.add_all([late_req, far_req, foreign_req])
    db.commit()
    db.refresh(late_req)
    db.refresh(far_req)
    db.refresh(foreign_req)
    late_req_id = late_req.id
    far_req_id = far_req.id
    foreign_req_id = foreign_req.id
    driver_trip_id = driver_trip.id

    for req_id in (late_req_id, far_req_id, foreign_req_id):
        response = client.patch(
            f"/trip-requests/{req_id}",
            headers=_headers(driver),
            json={"status": "accepted"},
        )
        assert response.status_code == 409, response.text

    db.expire_all()
    assert db.get(models.TripRequest, late_req_id).status == "pending"
    assert db.get(models.TripRequest, far_req_id).status == "pending"
    assert db.get(models.TripRequest, foreign_req_id).status == "pending"
    assert db.get(models.Trip, driver_trip_id).seats_taken == 0


def test_accept_rejects_legacy_request_without_requester_trip(client, db):
    driver = _user(db, "+996555123468", "Водитель Legacy")
    passenger = _user(db, "+996555123469", "Пассажир Legacy")
    today = main.get_bishkek_today_str()
    driver_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        date=today,
        seats=3,
        seats_taken=0,
        status="active",
    )
    db.add(driver_trip)
    db.commit()
    db.refresh(driver_trip)
    legacy = models.TripRequest(
        trip_id=driver_trip.id,
        requester_trip_id=None,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="pending",
    )
    db.add(legacy)
    db.commit()
    db.refresh(legacy)
    legacy_id = legacy.id
    driver_trip_id = driver_trip.id

    accepted = client.patch(
        f"/trip-requests/{legacy_id}",
        headers=_headers(driver),
        json={"status": "accepted"},
    )
    assert accepted.status_code == 409, accepted.text
    db.expire_all()
    assert db.get(models.TripRequest, legacy_id).status == "pending"
    assert db.get(models.Trip, driver_trip_id).seats_taken == 0

    declined = client.patch(
        f"/trip-requests/{legacy_id}",
        headers=_headers(driver),
        json={"status": "declined"},
    )
    assert declined.status_code == 200, declined.text
    db.expire_all()
    assert db.get(models.TripRequest, legacy_id).status == "declined"


def test_matches_bbox_prefilter_skips_far_routes_and_keeps_legacy_rows(
    client, db, monkeypatch
):
    searcher = _user(db, "+996555123461", "Ищущий")
    near_driver = _user(db, "+996555123462", "Ближний")
    far_driver = _user(db, "+996555123463", "Дальний")
    legacy_driver = _user(db, "+996555123464", "Старый")
    today = main.get_bishkek_today_str()

    near = models.Trip(
        user_id=near_driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        origin_lat=42.8380,
        origin_lng=74.5520,
        dest_lat=42.8757,
        dest_lng=74.6131,
        time="09:00",
        date=today,
        seats=3,
        status="active",
    )
    far = models.Trip(
        user_id=far_driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        origin_lat=40.5283,
        origin_lng=72.7985,
        dest_lat=40.54,
        dest_lng=72.81,
        time="09:00",
        date=today,
        seats=3,
        status="active",
    )
    legacy = models.Trip(
        user_id=legacy_driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=today,
        seats=3,
        status="active",
    )
    db.add_all([near, far, legacy])
    db.commit()
    for trip in (near, far, legacy):
        db.refresh(trip)

    processed: list[int] = []
    original = trips_router.match_trip_pair

    def spy(searcher_trip, candidate, **kwargs):
        processed.append(candidate.id)
        return original(searcher_trip, candidate, **kwargs)

    monkeypatch.setattr(trips_router, "match_trip_pair", spy)

    response = client.get(
        "/trips/matches",
        headers=_headers(searcher),
        params={
            "role": "passenger",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "origin_lat": 42.8380,
            "origin_lng": 74.5520,
            "dest_lat": 42.8757,
            "dest_lng": 74.6131,
            "time": "09:00",
            "date": today,
        },
    )
    assert response.status_code == 200, response.text

    # The far row is removed by SQL; the legacy row without coordinates stays
    # for the text fallback.
    assert far.id not in processed
    assert near.id in processed
    assert legacy.id in processed
    returned = {item["id"] for item in response.json()}
    assert returned == {near.id, legacy.id}


def test_driver_matches_bbox_keeps_on_route_passenger_and_filters_far(
    client, db, monkeypatch
):
    driver = _user(db, "+996555123469", "Водитель")
    on_route_user = _user(db, "+996555123470", "Попутчик")
    far_user = _user(db, "+996555123471", "Дальний")
    today = main.get_bishkek_today_str()

    # Points on the Ала-Арча -> ЦУМ line, about 1.6 km from each endpoint.
    on_route = models.Trip(
        user_id=on_route_user.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        origin_lat=42.8474,
        origin_lng=74.5673,
        dest_lat=42.8663,
        dest_lng=74.5978,
        time="09:00",
        date=today,
        seats=1,
        status="active",
    )
    far = models.Trip(
        user_id=far_user.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        origin_lat=40.5283,
        origin_lng=72.7985,
        dest_lat=40.54,
        dest_lng=72.81,
        time="09:00",
        date=today,
        seats=1,
        status="active",
    )
    db.add_all([on_route, far])
    db.commit()
    for trip in (on_route, far):
        db.refresh(trip)

    processed: list[int] = []
    original = trips_router.match_trip_pair

    def spy(searcher_trip, candidate, **kwargs):
        processed.append(candidate.id)
        return original(searcher_trip, candidate, **kwargs)

    monkeypatch.setattr(trips_router, "match_trip_pair", spy)

    response = client.get(
        "/trips/matches",
        headers=_headers(driver),
        params={
            "role": "driver",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "origin_lat": 42.8380,
            "origin_lng": 74.5520,
            "dest_lat": 42.8757,
            "dest_lng": 74.6131,
            "time": "09:00",
            "date": today,
            "seats": 3,
        },
    )
    assert response.status_code == 200, response.text

    # The far passenger is removed by SQL and never reaches the matcher.
    assert far.id not in processed
    assert on_route.id in processed
    returned = {item["id"] for item in response.json()}
    assert returned == {on_route.id}


def test_matches_pagination_is_stable_and_has_no_overlap(client, db):
    searcher = _user(db, "+996555123465", "Ищущий")
    drivers = [
        _user(db, f"+99655512346{index}", f"Водитель {index}")
        for index in range(6, 9)
    ]
    today = main.get_bishkek_today_str()
    trips = []
    for index, driver in enumerate(drivers):
        trip = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="Ала-Арча",
            destination="ЦУМ",
            origin_lat=42.8380,
            origin_lng=74.5520,
            dest_lat=42.8757,
            dest_lng=74.6131,
            time=f"09:0{index}",
            date=today,
            seats=3,
            status="active",
        )
        trips.append(trip)
    db.add_all(trips)
    db.commit()

    params = {
        "role": "passenger",
        "origin": "Ала-Арча",
        "destination": "ЦУМ",
        "origin_lat": 42.8380,
        "origin_lng": 74.5520,
        "dest_lat": 42.8757,
        "dest_lng": 74.6131,
        "time": "09:00",
        "date": today,
    }
    headers = _headers(searcher)

    full = client.get("/trips/matches", headers=headers, params=params)
    assert full.status_code == 200, full.text
    full_ids = [item["id"] for item in full.json()]
    assert len(full_ids) == 3

    first = client.get(
        "/trips/matches", headers=headers, params={**params, "limit": 2, "offset": 0}
    )
    second = client.get(
        "/trips/matches", headers=headers, params={**params, "limit": 2, "offset": 2}
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    first_ids = [item["id"] for item in first.json()]
    second_ids = [item["id"] for item in second.json()]
    assert first_ids == full_ids[:2]
    assert second_ids == full_ids[2:]
    assert not set(first_ids) & set(second_ids)

    invalid = client.get(
        "/trips/matches", headers=headers, params={**params, "limit": 0}
    )
    assert invalid.status_code == 422


def test_matches_default_page_caps_at_100_and_explicit_limit_reaches_all(client, db):
    searcher = _user(db, "+996555123472", "Ищущий")
    today = main.get_bishkek_today_str()

    drivers = [
        models.User(
            name=f"Водитель {index}",
            phone=f"+99655512{index:04d}",
            is_verified=True,
        )
        for index in range(101)
    ]
    db.add_all(drivers)
    db.flush()
    driver_ids = [driver.id for driver in drivers]
    db.commit()
    db.bulk_insert_mappings(
        models.Trip,
        [
            {
                "user_id": driver_id,
                "role": "driver",
                "origin": "Ала-Арча",
                "destination": "ЦУМ",
                "origin_lat": 42.8380,
                "origin_lng": 74.5520,
                "dest_lat": 42.8757,
                "dest_lng": 74.6131,
                "time": "09:00",
                "date": today,
                "seats": 3,
                "seats_taken": 0,
                "status": "active",
            }
            for driver_id in driver_ids
        ],
    )
    db.commit()

    params = {
        "role": "passenger",
        "origin": "Ала-Арча",
        "destination": "ЦУМ",
        "origin_lat": 42.8380,
        "origin_lng": 74.5520,
        "dest_lat": 42.8757,
        "dest_lng": 74.6131,
        "time": "09:00",
        "date": today,
    }
    headers = _headers(searcher)

    default_page = client.get("/trips/matches", headers=headers, params=params)
    assert default_page.status_code == 200, default_page.text
    assert len(default_page.json()) == 100
    assert default_page.headers.get("x-has-more") == "true"

    second_page = client.get(
        "/trips/matches",
        headers=headers,
        params={**params, "offset": 100},
    )
    assert second_page.status_code == 200, second_page.text
    assert len(second_page.json()) == 1
    assert second_page.headers.get("x-has-more") == "false"

    full = client.get(
        "/trips/matches", headers=headers, params={**params, "limit": 500}
    )
    assert full.status_code == 200, full.text
    assert len(full.json()) == 101
    assert full.headers.get("x-has-more") == "false"


def test_matches_poll_and_pagination_do_not_spam_search_funnel(client, db):
    searcher = _user(db, "+996555123499", "Поисковик")
    headers = _headers(searcher)
    params = {
        "role": "passenger",
        "origin": "Ала-Арча",
        "destination": "ЦУМ",
        "time": "09:00",
    }

    assert db.query(models.FunnelEvent).filter_by(stage="search").count() == 0
    assert client.get("/trips/matches", headers=headers, params=params).status_code == 200
    assert client.get("/trips/matches", headers=headers, params={**params, "poll": "true"}).status_code == 200
    assert client.get("/trips/matches", headers=headers, params={**params, "offset": 100}).status_code == 200
    assert db.query(models.FunnelEvent).filter_by(stage="search").count() == 1


def test_rate_limiter_stops_probing_dead_redis():
    class BrokenClient:
        def __init__(self):
            self.calls = 0

        def eval(self, *args):
            self.calls += 1
            raise RuntimeError("redis down")

    broken = BrokenClient()
    limiter = RateLimiter("redis://127.0.0.1:6379/0")
    limiter._get_client = lambda: broken

    assert limiter.hit_sync("auth:test:1", 5, 60) is True
    assert limiter.hit_sync("auth:test:1", 5, 60) is True
    assert broken.calls == 1

    limiter._redis_fail_until = 0.0
    assert limiter.hit_sync("auth:test:1", 5, 60) is True
    assert broken.calls == 2


class _BrokenRedis:
    def __init__(self) -> None:
        self.calls = 0

    def eval(self, *args):
        self.calls += 1
        raise ConnectionError("redis down")


def _broken_limiter():
    limiter = RateLimiter("redis://127.0.0.1:6379/0")
    broken = _BrokenRedis()
    limiter._get_client = lambda: broken
    return limiter, broken


def test_rate_limiter_strict_mode_fails_closed_without_touching_memory():
    limiter, broken = _broken_limiter()

    with pytest.raises(RateLimitUnavailableError):
        limiter.hit_sync("auth:strict:1", 5, 60, fail_closed=True)
    with pytest.raises(RateLimitUnavailableError):
        limiter.hit_sync("auth:strict:1", 5, 60, fail_closed=True)
    assert broken.calls == 1
    assert limiter._memory == {}
    assert limiter._memory_windows == {}

    # After the cooldown the limiter probes Redis again and still fails closed.
    limiter._redis_fail_until = 0.0
    with pytest.raises(RateLimitUnavailableError):
        limiter.hit_sync("auth:strict:1", 5, 60, fail_closed=True)
    assert broken.calls == 2
    assert limiter._memory == {}

    # Non-sensitive limits keep the availability fallback during the outage.
    assert limiter.hit_sync("auth:fallback:1", 5, 60) is True
    assert limiter._memory


def test_rate_limiter_strict_mode_uses_memory_when_redis_is_not_configured():
    limiter = RateLimiter("")

    assert limiter.hit_sync("auth:local:1", 1, 60, fail_closed=True) is True
    assert limiter.hit_sync("auth:local:1", 1, 60, fail_closed=True) is False


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/auth/send-code", {"phone": "+996555129001"}),
        ("/auth/verify-code", {"phone": "+996555129001", "code": "123456"}),
        (
            "/auth/login-password",
            {"phone": "+996555129001", "password": "secret123"},
        ),
        ("/auth/telegram-challenge", None),
        (
            "/auth/telegram-challenge/status",
            {"challenge_id": "c" * 16, "verifier": "v" * 20},
        ),
        (
            "/auth/telegram-challenge/complete",
            {"challenge_id": "c" * 16, "verifier": "v" * 20},
        ),
        ("/auth/exchange-code", {"code": "x" * 30}),
    ],
)
def test_sensitive_auth_endpoints_fail_closed_when_redis_is_down(
    client, monkeypatch, path, body
):
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("routers.auth.get_rate_limiter", lambda: limiter)

    if body is None:
        response = client.post(path)
    else:
        response = client.post(path, json=body)

    assert response.status_code == 503
    assert response.json() == {"detail": RATE_LIMIT_UNAVAILABLE_DETAIL}
    assert broken.calls == 1
    assert limiter._memory == {}


def test_login_code_endpoint_fails_closed_when_redis_is_down(client, db, monkeypatch):
    user = _user(db, "+996555129002", "Код")
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("routers.auth.get_rate_limiter", lambda: limiter)

    response = client.post("/auth/login-code", headers=_headers(user))

    assert response.status_code == 503
    assert response.json() == {"detail": RATE_LIMIT_UNAVAILABLE_DETAIL}
    assert broken.calls == 1
    assert db.query(models.LoginCode).filter(models.LoginCode.user_id == user.id).count() == 0
    assert limiter._memory == {}


def test_refresh_endpoint_fails_closed_when_redis_is_down(client, db, monkeypatch):
    user = _user(db, "+996555129003", "Сессия")
    refresh_token = auth.issue_refresh_token(user, db)
    db.commit()
    csrf = "csrf-token-for-rate-limit-test"
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("routers.auth.get_rate_limiter", lambda: limiter)

    client.cookies.set(auth_router.REFRESH_COOKIE_NAME, refresh_token)
    client.cookies.set(auth_router.CSRF_COOKIE_NAME, csrf)
    response = client.post(
        "/auth/refresh",
        headers={auth_router.CSRF_HEADER_NAME: csrf},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": RATE_LIMIT_UNAVAILABLE_DETAIL}
    assert broken.calls == 1
    assert limiter._memory == {}


def test_password_update_fails_closed_when_redis_is_down(client, db, monkeypatch):
    user = _user(db, "+996555129004", "Пароль")
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("rate_limit.get_rate_limiter", lambda: limiter)

    response = client.post(
        "/auth/password",
        headers=_headers(user),
        json={"new_password": "StrongPass123!"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": RATE_LIMIT_UNAVAILABLE_DETAIL}
    assert broken.calls == 1
    db.expire_all()
    assert db.get(models.User, user.id).password_hash is None
    assert limiter._memory == {}


def test_password_remove_fails_closed_when_redis_is_down(client, db, monkeypatch):
    user = _user(db, "+996555129008", "Удаление пароля")
    old_hash = auth.hash_password("StrongPass123!")
    user.password_hash = old_hash
    db.commit()
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("rate_limit.get_rate_limiter", lambda: limiter)

    response = client.post(
        "/auth/password/remove",
        headers=_headers(user),
        json={"current_password": "StrongPass123!"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": RATE_LIMIT_UNAVAILABLE_DETAIL}
    assert broken.calls == 1
    db.expire_all()
    assert db.get(models.User, user.id).password_hash == old_hash
    assert limiter._memory == {}


def test_oauth_login_fails_closed_when_redis_is_down(client, monkeypatch):
    monkeypatch.setattr(
        "routers.oauth.auth_oauth.provider_configured", lambda provider: True
    )
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("routers.oauth.get_rate_limiter", lambda: limiter)

    response = client.post(
        "/auth/oauth/google", json={"id_token": "x" * 40}
    )

    assert response.status_code == 503
    assert response.json() == {"detail": RATE_LIMIT_UNAVAILABLE_DETAIL}
    assert broken.calls == 1
    assert limiter._memory == {}


def test_oauth_link_fails_closed_when_redis_is_down(client, db, monkeypatch):
    user = _user(db, "+996555129009", "Привязка")
    monkeypatch.setattr(
        "routers.oauth.auth_oauth.provider_configured", lambda provider: True
    )
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("routers.oauth.get_rate_limiter", lambda: limiter)

    response = client.post(
        "/auth/oauth/google/link",
        headers=_headers(user),
        json={"id_token": "x" * 40},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": RATE_LIMIT_UNAVAILABLE_DETAIL}
    assert broken.calls == 1
    assert (
        db.query(models.OAuthIdentity).filter_by(user_id=user.id).count() == 0
    )
    assert limiter._memory == {}


def test_bot_login_link_fails_closed_when_redis_is_down(client, db, monkeypatch):
    user = _user(db, "+996555129005", "Бот")
    db.add(
        models.TelegramBinding(
            phone=user.phone,
            phone_normalized="996555129005",
            chat_id=900129005,
        )
    )
    db.commit()
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("routers.bot.get_rate_limiter", lambda: limiter)
    sent = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text, reply_markup))
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)

    response = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900129005},
                "from": {"id": 900129005, "first_name": "Бот"},
                "text": "/login",
            }
        },
    )

    assert response.status_code == 200
    assert sent and sent[-1][0] == 900129005
    assert "временно недоступен" in sent[-1][1]
    assert db.query(models.LoginCode).filter(models.LoginCode.user_id == user.id).count() == 0
    assert broken.calls == 1
    assert limiter._memory == {}


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/users/me/phone/send-code", {"phone": "+996555129006"}),
        ("/users/me/phone/verify", {"phone": "+996555129006", "code": "123456"}),
    ],
)
def test_phone_bind_endpoints_fail_closed_when_redis_is_down(
    client, db, monkeypatch, path, body
):
    user = models.User(name="OAuth", phone=None, is_verified=False)
    db.add(user)
    db.commit()
    db.refresh(user)
    limiter, broken = _broken_limiter()
    monkeypatch.setattr("rate_limit.get_rate_limiter", lambda: limiter)

    response = client.post(path, headers=_headers(user), json=body)

    assert response.status_code == 503
    assert response.json() == {"detail": RATE_LIMIT_UNAVAILABLE_DETAIL}
    assert broken.calls == 1
    assert limiter._memory == {}
    assert db.query(models.SmsCode).count() == 0


def test_otp_fallback_budget_fails_closed_when_redis_is_down(monkeypatch):
    class _NoHttp:
        def __init__(self, *args, **kwargs):
            raise AssertionError("fallback HTTP must not be called when Redis is down")

    async def scenario():
        limiter, broken = _broken_limiter()
        monkeypatch.setattr("auth_delivery.get_rate_limiter", lambda: limiter)
        monkeypatch.setattr("auth_delivery.httpx.AsyncClient", _NoHttp)
        provider = auth_delivery.WebhookFallbackDeliveryProvider(
            webhook_url="https://example.invalid/send",
            webhook_token="test-token",
        )

        result = await provider.send_code(
            "+996555129007", "996555129007", "123456", None
        )

        assert result is False
        assert broken.calls == 1
        assert limiter._memory == {}

    asyncio.run(scenario())


def test_legacy_phone_format_still_resolves(db):
    user = _user(db, "555123456")
    found = auth.find_user_by_phone(
        db,
        "+996555123456",
        "+996 555 123 456",
        "996555123456",
    )
    assert found is not None
    assert found.id == user.id


def test_account_deletion_anonymizes_chat_and_review(client, db):
    victim = _user(db, "+996555123461", "Удаляемый")
    other = _user(db, "+996555123462", "Другой")
    trip = models.Trip(
        user_id=other.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        status="completed",
        seats=3,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    message = models.ChatMessage(
        trip_id=trip.id,
        sender_id=victim.id,
        text="Мой номер +996555123461",
        timestamp="09:00",
    )
    review = models.Review(
        user_id=other.id,
        author_id=victim.id,
        author_name="Удаляемый",
        trip_id=trip.id,
        text="Хорошая поездка",
        rating=5,
    )
    db.add_all([message, review])
    db.commit()
    db.refresh(message)
    db.refresh(review)
    message_id, review_id = message.id, review.id

    deleted = client.delete("/users/me", headers=_headers(victim))
    assert deleted.status_code == 200, deleted.text

    db.expire_all()
    stored_message = db.get(models.ChatMessage, message_id)
    stored_review = db.get(models.Review, review_id)
    assert stored_message.text == "[удалено]"
    assert stored_message.sender_id is None
    assert stored_review.author_name == "Удалённый пользователь"
    assert stored_review.author_id is None

    history = client.get(
        f"/trips/{trip.id}/messages",
        headers=_headers(other),
    )
    assert history.status_code == 200, history.text
    messages = history.json()
    assert len(messages) == 1
    assert messages[0]["text"] == "[удалено]"
    assert messages[0]["sender_id"] is None


def test_scheduled_trip_surfaces_in_active_trip_on_its_date_and_completes(client, db):
    driver = _user(db, "+996555123501", "Водитель дня")
    passenger = _user(db, "+996555123502", "Пассажир дня")
    today = main.get_bishkek_today_str()
    driver_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=today,
        seats=3,
        seats_taken=1,
        status="scheduled",
    )
    passenger_trip = models.Trip(
        user_id=passenger.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=today,
        seats=1,
        status="scheduled",
    )
    db.add_all([driver_trip, passenger_trip])
    db.flush()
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

    drv_active = client.get("/users/me/active-trip", headers=_headers(driver))
    assert drv_active.status_code == 200
    assert drv_active.json()["found"] is True
    assert drv_active.json()["trip_id"] == driver_trip.id

    pax_active = client.get("/users/me/active-trip", headers=_headers(passenger))
    assert pax_active.status_code == 200
    assert pax_active.json()["found"] is True
    assert pax_active.json()["trip_id"] == driver_trip.id

    # Passenger cannot complete before driver starts the trip.
    early_complete = client.patch(
        f"/trips/{driver_trip.id}/status",
        headers=_headers(passenger),
        json={"status": "completed"},
    )
    assert early_complete.status_code == 409, early_complete.text

    start = client.patch(
        f"/trips/{driver_trip.id}/status",
        headers=_headers(driver),
        json={"status": "in_progress"},
    )
    assert start.status_code == 200, start.text

    complete = client.patch(
        f"/trips/{driver_trip.id}/status",
        headers=_headers(passenger),
        json={"status": "completed"},
    )
    assert complete.status_code == 200, complete.text


def test_double_booking_same_requester_trip_is_blocked(client, db):
    driver_a = _user(db, "+996555123511", "Водитель А")
    driver_b = _user(db, "+996555123512", "Водитель Б")
    passenger = _user(db, "+996555123513", "Двойной пассажир")
    tomorrow = (date.fromisoformat(main.get_bishkek_today_str()) + timedelta(days=1)).isoformat()
    trip_a = models.Trip(
        user_id=driver_a.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=tomorrow,
        seats=3,
        status="scheduled",
    )
    trip_b = models.Trip(
        user_id=driver_b.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:05",
        date=tomorrow,
        seats=3,
        status="scheduled",
    )
    pax_trip = models.Trip(
        user_id=passenger.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=tomorrow,
        seats=1,
        status="scheduled",
    )
    db.add_all([trip_a, trip_b, pax_trip])
    db.flush()
    req_a = models.TripRequest(
        trip_id=trip_a.id,
        requester_trip_id=pax_trip.id,
        requester_id=passenger.id,
        driver_id=driver_a.id,
        status="pending",
    )
    req_b = models.TripRequest(
        trip_id=trip_b.id,
        requester_trip_id=pax_trip.id,
        requester_id=passenger.id,
        driver_id=driver_b.id,
        status="pending",
    )
    db.add_all([req_a, req_b])
    db.commit()

    accept_a = client.patch(
        f"/trip-requests/{req_a.id}",
        headers=_headers(driver_a),
        json={"status": "accepted"},
    )
    assert accept_a.status_code == 200, accept_a.text

    accept_b = client.patch(
        f"/trip-requests/{req_b.id}",
        headers=_headers(driver_b),
        json={"status": "accepted"},
    )
    assert accept_b.status_code in (400, 409)
    db.expire_all()
    assert db.get(models.Trip, trip_b.id).seats_taken == 0


def test_passenger_cancelling_own_trip_id_releases_driver_seats(client, db):
    driver = _user(db, "+996555123521", "Водитель")
    passenger = _user(db, "+996555123522", "Пассажир")
    today = main.get_bishkek_today_str()
    drv_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="23:59",
        date=today,
        seats=2,
        seats_taken=2,
        status="matched",
    )
    pax_trip = models.Trip(
        user_id=passenger.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="23:59",
        date=today,
        seats=2,
        status="matched",
    )
    db.add_all([drv_trip, pax_trip])
    db.flush()
    req = models.TripRequest(
        trip_id=drv_trip.id,
        requester_trip_id=pax_trip.id,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="accepted",
    )
    db.add(req)
    db.commit()

    res = client.patch(
        f"/trips/{pax_trip.id}/status",
        headers=_headers(passenger),
        json={"status": "cancelled"},
    )
    assert res.status_code == 200, res.text
    db.expire_all()
    assert db.get(models.Trip, drv_trip.id).seats_taken == 0
    assert db.get(models.Trip, drv_trip.id).status == "active"
    assert db.get(models.TripRequest, req.id).status == "cancelled"


def test_review_unique_indexes_reject_duplicates_and_allow_anonymized_rows(client, db):
    driver = _user(db, "+996555123541", "Водитель")
    author_a = _user(db, "+996555123542", "Автор A")
    author_b = _user(db, "+996555123543", "Автор B")
    trip_one = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        seats=3,
        status="completed",
    )
    trip_two = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="10:00",
        seats=3,
        status="completed",
    )
    db.add_all([trip_one, trip_two])
    db.commit()
    db.refresh(trip_one)
    db.refresh(trip_two)

    db.add(
        models.Review(
            user_id=driver.id,
            author_id=author_a.id,
            author_name=author_a.name,
            trip_id=trip_one.id,
            text="Первый отзыв",
            rating=5,
        )
    )
    db.commit()
    db.add(
        models.Review(
            user_id=driver.id,
            author_id=author_a.id,
            author_name=author_a.name,
            trip_id=trip_one.id,
            text="Дубль",
            rating=1,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # The partial index is scoped per trip, so another completed trip is allowed.
    db.add(
        models.Review(
            user_id=driver.id,
            author_id=author_a.id,
            author_name=author_a.name,
            trip_id=trip_two.id,
            text="Вторая поездка",
            rating=4,
        )
    )
    db.commit()

    db.add(
        models.Review(
            user_id=driver.id,
            author_id=author_b.id,
            author_name=author_b.name,
            trip_id=None,
            text="Старый отзыв",
            rating=5,
        )
    )
    db.commit()
    db.add(
        models.Review(
            user_id=driver.id,
            author_id=author_b.id,
            author_name=author_b.name,
            trip_id=None,
            text="Дубль без поездки",
            rating=1,
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # Anonymized reviews (author_id NULL) never collide after account deletion.
    db.add_all(
        [
            models.Review(
                user_id=driver.id,
                author_id=None,
                author_name="Удалённый пользователь",
                trip_id=trip_one.id,
                text="Удалённый отзыв 1",
                rating=5,
            ),
            models.Review(
                user_id=driver.id,
                author_id=None,
                author_name="Удалённый пользователь",
                trip_id=trip_one.id,
                text="Удалённый отзыв 2",
                rating=5,
            ),
        ]
    )
    db.commit()


def test_review_unique_index_migration_collapses_duplicates_and_recounts_rating():
    import importlib.util
    from pathlib import Path

    from sqlalchemy import create_engine, text

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "e9c1a4f7b2d8_unique_review_indexes.py"
    )
    spec = importlib.util.spec_from_file_location("review_unique_migration", migration_path)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, trust_rating FLOAT)"))
        conn.execute(
            text(
                "CREATE TABLE reviews ("
                "id INTEGER PRIMARY KEY, user_id INTEGER, author_id INTEGER, "
                "trip_id INTEGER, rating INTEGER)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO reviews (id, user_id, author_id, trip_id, rating) VALUES "
                "(1, 1, 10, 100, 5),"
                "(2, 1, 10, 100, 1),"
                "(3, 1, 10, 101, 3),"
                "(4, 1, 11, NULL, 4),"
                "(5, 1, 11, NULL, 1),"
                "(6, 1, NULL, 100, 5),"
                "(7, 1, NULL, 100, 5),"
                "(8, NULL, 12, 100, 1),"
                "(9, NULL, 12, 100, 1)"
            )
        )
        conn.execute(text("INSERT INTO users (id, trust_rating) VALUES (1, 5.0), (2, 5.0)"))
    with engine.begin() as conn:
        migration._dedupe_reviews(conn)
    with engine.connect() as conn:
        remaining = [
            row[0]
            for row in conn.execute(text("SELECT id FROM reviews ORDER BY id")).fetchall()
        ]
        ratings = dict(
            conn.execute(text("SELECT id, trust_rating FROM users")).fetchall()
        )
    engine.dispose()

    # The oldest review per (user, author, trip) or (user, author) is kept.
    # Anonymized rows and rows with NULL user_id cannot collide in the indexes.
    assert remaining == [1, 3, 4, 6, 7, 8, 9]
    # Kept ratings for user 1: 5 + 3 + 4 + 5 + 5 = 22 over 5 reviews.
    assert ratings[1] == pytest.approx(4.4)
    assert ratings[2] == pytest.approx(5.0)


def test_data_retention_locks_rated_users_before_deleting_reviews(client, db, monkeypatch):
    import trip_maintenance
    from trip_locks import lock_user_rows as real_lock_user_rows

    monkeypatch.setenv("RETENTION_ENABLED", "true")
    driver = _user(db, "+996555123544", "Водитель retention")
    author_old = _user(db, "+996555123545", "Автор старый")
    author_recent = _user(db, "+996555123546", "Автор свежий")
    old_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=(date.today() - timedelta(days=500)).isoformat(),
        seats=3,
        status="completed",
    )
    recent_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        date=main.get_bishkek_today_str(),
        seats=3,
        status="completed",
    )
    db.add_all([old_trip, recent_trip])
    db.commit()
    db.refresh(old_trip)
    db.refresh(recent_trip)
    old_trip_id = old_trip.id
    driver_id = driver.id
    db.add_all(
        [
            models.Review(
                user_id=driver_id,
                author_id=author_old.id,
                author_name=author_old.name,
                trip_id=old_trip_id,
                text="Старый отзыв",
                rating=1,
            ),
            models.Review(
                user_id=driver_id,
                author_id=author_recent.id,
                author_name=author_recent.name,
                trip_id=recent_trip.id,
                text="Свежий отзыв",
                rating=4,
            ),
        ]
    )
    driver.trust_rating = 1.0
    db.commit()

    lock_calls = []

    def tracking_lock(session, user_ids=()):
        ids = list(user_ids)
        lock_calls.append(ids)
        assert (
            session.query(models.Review)
            .filter(models.Review.trip_id == old_trip_id)
            .count()
            == 1
        )
        return real_lock_user_rows(session, ids)

    monkeypatch.setattr(trip_maintenance, "lock_user_rows", tracking_lock)
    stats = trip_maintenance.apply_data_retention(db)

    assert stats["deleted_reviews"] == 1
    assert lock_calls == [[driver_id]]
    db.expire_all()
    assert db.get(models.User, driver_id).trust_rating == pytest.approx(4.0)
    assert db.query(models.Review).filter(models.Review.trip_id == old_trip_id).count() == 0


def test_cannot_submit_duplicate_review_across_linked_trip_ids(client, db):
    driver = _user(db, "+996555123531", "Водитель")
    passenger = _user(db, "+996555123532", "Пассажир")
    drv_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        seats=3,
        status="completed",
    )
    pax_trip = models.Trip(
        user_id=passenger.id,
        role="passenger",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        seats=1,
        status="completed",
    )
    db.add_all([drv_trip, pax_trip])
    db.flush()
    db.add(
        models.TripRequest(
            trip_id=drv_trip.id,
            requester_trip_id=pax_trip.id,
            requester_id=passenger.id,
            driver_id=driver.id,
            status="completed",
        )
    )
    db.commit()

    first = client.post(
        "/reviews/",
        headers=_headers(passenger),
        json={"user_id": driver.id, "trip_id": drv_trip.id, "rating": 5, "text": "Отлично"},
    )
    assert first.status_code == 200, first.text

    second = client.post(
        "/reviews/",
        headers=_headers(passenger),
        json={"user_id": driver.id, "trip_id": None, "rating": 1, "text": "Дубль"},
    )
    assert second.status_code == 409

    third = client.post(
        "/reviews/",
        headers=_headers(passenger),
        json={"user_id": driver.id, "trip_id": pax_trip.id, "rating": 1, "text": "Дубль 2"},
    )
    assert third.status_code == 409


def test_review_without_trip_id_derives_completed_trip(client, db):
    driver = _user(db, "+996555123533", "Водитель")
    passenger = _user(db, "+996555123534", "Пассажир")
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="09:00",
        seats=3,
        status="completed",
    )
    db.add(trip)
    db.flush()
    db.add(
        models.TripRequest(
            trip_id=trip.id,
            requester_id=passenger.id,
            driver_id=driver.id,
            status="completed",
        )
    )
    db.commit()

    response = client.post(
        "/reviews/",
        headers=_headers(passenger),
        json={"user_id": driver.id, "rating": 5, "text": "Без trip_id"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["trip_id"] == trip.id

    db.expire_all()
    review = db.get(models.Review, body["id"])
    assert review is not None
    assert review.trip_id == trip.id


def test_telegram_binding_phone_normalized_backfill_migration():
    import importlib.util
    from pathlib import Path

    from sqlalchemy import create_engine, text

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "b7d4e9f2a6c1_backfill_telegram_binding_phone_normalized.py"
    )
    spec = importlib.util.spec_from_file_location(
        "telegram_binding_backfill_migration", migration_path
    )
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE telegram_bindings ("
            "id INTEGER PRIMARY KEY, phone VARCHAR, phone_normalized VARCHAR)"
        ))
        conn.execute(text(
            "INSERT INTO telegram_bindings (id, phone, phone_normalized) VALUES "
            "(1, '0555990001', NULL), "
            "(2, '+996 555 990 002', '0555990002'), "
            "(3, '+996555990003', '996555990003'), "
            "(4, '555990005', NULL), "
            "(5, 'deleted_1_abc', NULL)"
        ))
        migration._backfill_telegram_bindings(conn)
    with engine.connect() as conn:
        rows = dict(
            conn.execute(
                text("SELECT id, phone_normalized FROM telegram_bindings ORDER BY id")
            ).fetchall()
        )
    engine.dispose()

    assert rows == {
        1: "996555990001",
        2: "996555990002",
        3: "996555990003",
        4: "996555990005",
        5: None,
    }
