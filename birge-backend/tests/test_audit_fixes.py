from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import auth
import database
import main
import models
from rate_limit import get_rate_limiter
from time_utils import get_bishkek_now, get_bishkek_today_str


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


def test_booked_future_passenger_excluded_from_matches_feed_and_duplicate_requests(client, db):
    driver1 = _user(db, "+996555110001", "Водитель 1")
    driver2 = _user(db, "+996555110002", "Водитель 2")
    passenger = _user(db, "+996555110003", "Пассажир")
    tomorrow = (get_bishkek_now() + timedelta(days=1)).strftime("%Y-%m-%d")

    d1_trip = client.post(
        "/trips/",
        headers=_headers(driver1),
        json={
            "role": "driver",
            "origin": "мкр. Асанбай",
            "destination": "ЦУМ (Центр)",
            "time": "09:00",
            "date": tomorrow,
            "seats": 3,
        },
    ).json()["id"]
    d2_trip = client.post(
        "/trips/",
        headers=_headers(driver2),
        json={
            "role": "driver",
            "origin": "мкр. Асанбай",
            "destination": "ЦУМ (Центр)",
            "time": "09:00",
            "date": tomorrow,
            "seats": 3,
        },
    ).json()["id"]
    pax_trip = client.post(
        "/trips/",
        headers=_headers(passenger),
        json={
            "role": "passenger",
            "origin": "мкр. Асанбай",
            "destination": "ЦУМ (Центр)",
            "time": "09:00",
            "date": tomorrow,
            "seats": 1,
        },
    ).json()["id"]

    req_id = client.post(
        "/trip-requests/",
        headers=_headers(passenger),
        json={"trip_id": d1_trip, "requester_trip_id": pax_trip},
    ).json()["id"]
    accept_resp = client.patch(
        f"/trip-requests/{req_id}",
        headers=_headers(driver1),
        json={"status": "accepted"},
    )
    assert accept_resp.status_code == 200

    # Driver 2 must NOT see the already-booked future passenger in matches or feed.
    matches_resp = client.get(
        "/trips/matches",
        headers=_headers(driver2),
        params={
            "role": "driver",
            "origin": "мкр. Асанбай",
            "destination": "ЦУМ (Центр)",
            "time": "09:00",
            "date": tomorrow,
            "seats": 3,
            "trip_id": d2_trip,
        },
    )
    assert matches_resp.status_code == 200
    assert all(m["id"] != pax_trip for m in matches_resp.json())

    feed_resp = client.get("/trips/feed", headers=_headers(driver2), params={"role": "passenger"})
    assert feed_resp.status_code == 200
    assert all(item["id"] != pax_trip for item in feed_resp.json())

    # Already-booked passenger cannot submit another request with the same requester_trip_id.
    dup_resp = client.post(
        "/trip-requests/",
        headers=_headers(passenger),
        json={"trip_id": d2_trip, "requester_trip_id": pax_trip},
    )
    assert dup_resp.status_code == 409


def test_active_trip_prefers_today_accepted_ride_over_newer_future_booking(client, db):
    driver_today = _user(db, "+996555120001", "Водитель Сегодня")
    driver_future = _user(db, "+996555120002", "Водитель Завтра")
    passenger = _user(db, "+996555120003", "Пассажир")
    today = get_bishkek_today_str()
    tomorrow = (get_bishkek_now() + timedelta(days=1)).strftime("%Y-%m-%d")

    t_today = models.Trip(
        user_id=driver_today.id,
        role="driver",
        origin="Джал",
        destination="ЦУМ",
        time="09:00",
        date=today,
        seats=3,
        seats_taken=1,
        status="in_progress",
    )
    t_future = models.Trip(
        user_id=driver_future.id,
        role="driver",
        origin="Ала-Арча",
        destination="Ошский рынок",
        time="08:00",
        date=tomorrow,
        seats=3,
        seats_taken=1,
        status="scheduled",
    )
    db.add_all([t_today, t_future])
    db.commit()
    db.refresh(t_today)
    db.refresh(t_future)

    db.add(models.TripRequest(
        trip_id=t_today.id,
        requester_id=passenger.id,
        driver_id=driver_today.id,
        status="accepted",
    ))
    db.commit()
    db.add(models.TripRequest(
        trip_id=t_future.id,
        requester_id=passenger.id,
        driver_id=driver_future.id,
        status="accepted",
    ))
    db.commit()

    resp = client.get("/users/me/active-trip", headers=_headers(passenger))
    assert resp.status_code == 200
    body = resp.json()
    assert body["found"] is True
    assert body["trip_id"] == t_today.id
    assert body["status"] == "in_progress"


def test_telegram_webhook_ignores_group_chats(client, db, monkeypatch):
    user = _user(db, "+996555130001", "Жертва")
    db.add(models.TelegramBinding(
        phone=user.phone,
        phone_normalized="996555130001",
        chat_id=-100123456,
    ))
    db.commit()

    sent = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append((chat_id, text))
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)

    resp = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": -100123456, "type": "supergroup"},
                "from": {"id": 999999, "first_name": "Атакующий"},
                "text": "/login",
            }
        },
    )
    assert resp.status_code == 200
    assert sent == []


def test_websocket_revokes_after_session_interval_even_with_empty_frames(client, db, monkeypatch):
    import routers.chat as chat_router

    monkeypatch.setattr(chat_router, "WS_SESSION_CHECK_SECONDS", 0.05)
    driver = _user(db, "+996555140001", "Водитель")
    passenger = _user(db, "+996555140002", "Пассажир")
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Джал",
        destination="ЦУМ",
        time="10:00",
        date=get_bishkek_today_str(),
        seats=3,
        seats_taken=1,
        status="active",
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    db.add(models.TripRequest(
        trip_id=trip.id,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="accepted",
    ))
    db.commit()

    ticket = auth.create_ws_ticket(passenger.id, trip.id, passenger.token_version or 0)
    with client.websocket_connect(f"/ws/chat/{trip.id}/{passenger.id}?ticket={ticket}") as ws:
        # Revoke passenger session via logout.
        logout_resp = client.post("/auth/logout", headers=_headers(passenger))
        assert logout_resp.status_code == 200

        # Wait past WS_SESSION_CHECK_SECONDS and send an empty frame.
        import time as _time
        _time.sleep(0.08)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.send_text("")
            ws.receive_text()
        assert exc.value.code == 1008


def test_review_on_second_trip_not_blocked_by_legacy_trip_id_none_review(client, db):
    driver = _user(db, "+996555150001", "Водитель")
    passenger = _user(db, "+996555150002", "Пассажир")
    today = get_bishkek_today_str()

    # Legacy review with trip_id=None
    db.add(models.Review(
        user_id=driver.id,
        author_id=passenger.id,
        author_name=passenger.name,
        trip_id=None,
        text="Старый отзыв",
        rating=5.0,
    ))
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Джал",
        destination="ЦУМ",
        time="11:00",
        date=today,
        seats=3,
        seats_taken=1,
        status="completed",
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    db.add(models.TripRequest(
        trip_id=trip.id,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="completed",
    ))
    db.commit()

    resp = client.post(
        "/reviews/",
        headers=_headers(passenger),
        json={"user_id": driver.id, "trip_id": trip.id, "rating": 5, "text": "Отличная новая поездка"},
    )
    assert resp.status_code == 200, resp.text
