"""Regression tests for passenger seat count and negotiable trip pricing.

AUD-021: a passenger must be able to say how many people travel and how much
they are ready to pay, and both roles may mark the price as negotiable.  A
negotiable price must never be stored as a fixed amount, otherwise the UI
shows "0 сом" which reads as a free ride.
"""
import pytest
from fastapi.testclient import TestClient

import auth
import database
import main
import models
from rate_limit import get_rate_limiter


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


def _user(db, phone: str, name: str):
    user = models.User(
        name=name,
        phone=phone,
        payment_bank="MBank",
        payment_details=phone,
        is_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _headers(user):
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': str(user.id)})}"}


def _payload(**overrides):
    payload = {
        "role": "passenger",
        "origin": "Ала-Арча",
        "destination": "ЦУМ",
        "time": "08:15",
        "date": main.get_bishkek_today_str(),
    }
    payload.update(overrides)
    return payload


def test_passenger_trip_stores_people_count_and_negotiable_price(client, db):
    passenger = _user(db, "+996551000222", "Айгуль")

    response = client.post(
        "/trips/",
        json=_payload(seats=2, price_per_seat=150, price_negotiable=True),
        headers=_headers(passenger),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["role"] == "passenger"
    assert body["seats"] == 2
    assert body["price_negotiable"] is True
    # Negotiable must not look like a fixed 150 som.
    assert body["price_per_seat"] == 0


def test_driver_fixed_price_is_preserved(client, db):
    driver = _user(db, "+996551000333", "Бакыт")

    response = client.post(
        "/trips/",
        json=_payload(role="driver", seats=3, price_per_seat=200),
        headers=_headers(driver),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["seats"] == 3
    assert body["price_per_seat"] == 200
    assert body["price_negotiable"] is False


def test_multi_seat_passenger_filtering_booking_and_cancel_release(client, db):
    small_driver = _user(db, "+996551000401", "Мало мест")
    big_driver = _user(db, "+996551000402", "Достаточно мест")
    passenger = _user(db, "+996551000403", "Компания")

    small_trip = client.post(
        "/trips/",
        json=_payload(role="driver", seats=1, price_per_seat=150),
        headers=_headers(small_driver),
    ).json()
    big_trip = client.post(
        "/trips/",
        json=_payload(role="driver", seats=3, price_per_seat=150),
        headers=_headers(big_driver),
    ).json()
    p_trip = client.post(
        "/trips/",
        json=_payload(role="passenger", seats=2, price_negotiable=True),
        headers=_headers(passenger),
    ).json()

    found = client.get(
        "/trips/matches",
        params={
            "role": "passenger",
            "origin": "Ала-Арча",
            "destination": "ЦУМ",
            "time": "08:15",
            "date": main.get_bishkek_today_str(),
            "seats": 2,
        },
        headers=_headers(passenger),
    )
    assert found.status_code == 200
    found_ids = [t["id"] for t in found.json()]
    assert big_trip["id"] in found_ids
    assert small_trip["id"] not in found_ids

    too_small = client.post(
        "/trip-requests/",
        json={"trip_id": small_trip["id"], "requester_trip_id": p_trip["id"]},
        headers=_headers(passenger),
    )
    assert too_small.status_code == 400

    req = client.post(
        "/trip-requests/",
        json={"trip_id": big_trip["id"], "requester_trip_id": p_trip["id"]},
        headers=_headers(passenger),
    )
    assert req.status_code == 200
    req_id = req.json()["id"]

    acc = client.patch(
        f"/trip-requests/{req_id}",
        json={"status": "accepted"},
        headers=_headers(big_driver),
    )
    assert acc.status_code == 200

    db.expire_all()
    refreshed = db.query(models.Trip).filter(models.Trip.id == big_trip["id"]).one()
    assert refreshed.seats_taken == 2

    cancel = client.patch(
        f"/trips/{big_trip['id']}/status",
        json={"status": "passenger_cancelled"},
        headers=_headers(passenger),
    )
    assert cancel.status_code == 200

    db.expire_all()
    after_cancel = db.query(models.Trip).filter(models.Trip.id == big_trip["id"]).one()
    assert after_cancel.seats_taken == 0


def test_create_trip_defaults_seats_by_role(client, db):
    driver = _user(db, "+996551000404", "Водитель дефолт")
    passenger = _user(db, "+996551000405", "Пассажир дефолт")

    p_payload = _payload(role="passenger")
    p_payload.pop("seats", None)
    d_payload = _payload(role="driver")
    d_payload.pop("seats", None)

    p_res = client.post("/trips/", json=p_payload, headers=_headers(passenger))
    d_res = client.post("/trips/", json=d_payload, headers=_headers(driver))
    assert p_res.status_code == 200, p_res.text
    assert d_res.status_code == 200, d_res.text
    assert p_res.json()["seats"] == 1
    assert d_res.json()["seats"] == 3
