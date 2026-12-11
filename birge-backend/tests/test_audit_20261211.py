"""Regression tests for the 2026-12-11 audit findings."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import auth
import auth_delivery
import database
import main
import models
from rate_limit import RateLimiter, get_rate_limiter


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
    assert user.photo == "https://i.pravatar.cc/150"
    assert "555123456" not in user.photo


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
