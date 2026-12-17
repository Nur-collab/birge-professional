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


def test_strip_webp_metadata_removes_exif_and_xmp_and_clears_vp8x_flags():
    from routers.users import _strip_image_metadata

    def _chunk(fourcc: bytes, payload: bytes) -> bytes:
        pad = b"\x00" if len(payload) % 2 else b""
        return fourcc + len(payload).to_bytes(4, "little") + payload + pad

    vp8x_payload = bytearray(10)
    vp8x_payload[0] = 0x1C  # Alpha + EXIF (0x08) + XMP (0x04)
    chunks = (
        _chunk(b"VP8X", bytes(vp8x_payload))
        + _chunk(b"VP8 ", b"\x01\x02\x03\x04")
        + _chunk(b"EXIF", b"GPS-LAT-42.87-SECRET")
        + _chunk(b"XMP ", b"<xmp>camera-model</xmp>")
    )
    raw = b"RIFF" + (4 + len(chunks)).to_bytes(4, "little") + b"WEBP" + chunks

    cleaned = _strip_image_metadata(raw, "image/webp")
    assert cleaned[:4] == b"RIFF"
    assert cleaned[8:12] == b"WEBP"
    assert int.from_bytes(cleaned[4:8], "little") == len(cleaned) - 8
    assert b"EXIF" not in cleaned
    assert b"XMP " not in cleaned
    assert b"GPS-LAT-42.87-SECRET" not in cleaned
    assert b"VP8 " in cleaned
    # VP8X flags cleared for EXIF (0x08) and XMP (0x04), Alpha (0x10) preserved.
    assert cleaned[12:16] == b"VP8X"
    assert cleaned[20] == 0x10


def test_late_cancellation_flags_after_departure_and_in_progress():
    from routers.trips import _is_late_cancellation

    now = get_bishkek_now()
    # 15 minutes AFTER scheduled departure -> late cancellation
    just_passed = now - timedelta(minutes=15)
    passed_trip = models.Trip(
        role="driver",
        time=just_passed.strftime("%H:%M"),
        date=just_passed.strftime("%Y-%m-%d"),
        status="matched",
    )
    assert _is_late_cancellation(passed_trip, has_accepted=True) is True

    # Stale overdue (> 2 hours past departure) but never started -> not counted as live no-show
    stale = now - timedelta(hours=3)
    stale_trip = models.Trip(
        role="driver",
        time=stale.strftime("%H:%M"),
        date=stale.strftime("%Y-%m-%d"),
        status="active",
    )
    assert _is_late_cancellation(stale_trip, has_accepted=True) is False

    # Same 3 hours old, but explicitly in_progress -> always penalized
    stale_trip.status = "in_progress"
    assert _is_late_cancellation(stale_trip, has_accepted=True) is True


def test_rate_limiter_cooldown_skips_broken_redis_and_preserves_window_ttl():
    from rate_limit import RateLimiter, get_active_redis_client

    limiter = RateLimiter(redis_url="redis://localhost:6379/0")

    class _BrokenRedis:
        def __init__(self):
            self.calls = 0

        def eval(self, *_args):
            self.calls += 1
            raise ConnectionError("redis down")

    broken = _BrokenRedis()
    limiter._client = broken
    try:
        assert limiter.hit_sync("cooldown:test", 2, 120) is True
        assert broken.calls == 1
        assert get_active_redis_client(limiter) is None
        # Second call uses memory fallback without touching Redis during cooldown.
        assert limiter.hit_sync("cooldown:test", 2, 120) is True
        assert broken.calls == 1
        assert limiter.hit_sync("cooldown:test", 2, 120) is False
        assert limiter._memory_windows["cooldown:test"] == 120
    finally:
        limiter._client = None
        limiter.reset_memory()


def test_collect_due_reminders_batches_telegram_bindings_without_n_plus_one(client, db, monkeypatch):
    import trip_maintenance

    now = get_bishkek_now()
    dep = now + timedelta(minutes=60)
    driver = _user(db, "+996555220001", "Водитель Батч")
    pax = _user(db, "+996555220002", "Пассажир Батч")
    db.add_all([
        models.TelegramBinding(phone=driver.phone, phone_normalized="996555220001", chat_id=1001),
        models.TelegramBinding(phone=pax.phone, phone_normalized="996555220002", chat_id=1002),
    ])
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        time=dep.strftime("%H:%M"),
        date=dep.strftime("%Y-%m-%d"),
        seats=3,
        seats_taken=1,
        status="scheduled",
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    db.add(models.TripRequest(
        trip_id=trip.id,
        requester_id=pax.id,
        driver_id=driver.id,
        status="accepted",
    ))
    db.commit()

    def _forbid_n_plus_one(*_args, **_kwargs):
        raise AssertionError("auth.get_telegram_chat_id should not be called when bindings exist in batch")

    monkeypatch.setattr(auth, "get_telegram_chat_id", _forbid_n_plus_one)
    deliveries = trip_maintenance._collect_due_reminders()
    assert len(deliveries) == 1
    _tid, _key, messages = deliveries[0]
    assert {cid for cid, _msg, _label, _dkey in messages} == {1001, 1002}


def test_rate_limit_lua_does_not_extend_ttl_on_allowed_hits():
    import rate_limit

    assert "count <= limit" not in rate_limit._RATE_LIMIT_LUA
    assert "count == 1 or redis.call('TTL', KEYS[1]) < 0" in rate_limit._RATE_LIMIT_LUA


def test_car_plate_hidden_until_accepted_and_completed_declines_pending(client, db):
    driver = _user(db, "+996555230001", "Водитель Номер")
    driver.car_plate = "01KG999ABC"
    pax1 = _user(db, "+996555230002", "Пассажир 1")
    pax2 = _user(db, "+996555230003", "Пассажир 2")
    today = get_bishkek_today_str()
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        time="14:00",
        date=today,
        seats=3,
        seats_taken=0,
        status="active",
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)

    pax1_trip = models.Trip(
        user_id=pax1.id,
        role="passenger",
        origin="ЦУМ",
        destination="Джал",
        time="14:00",
        date=today,
        seats=1,
        status="active",
    )
    pax2_trip = models.Trip(
        user_id=pax2.id,
        role="passenger",
        origin="ЦУМ",
        destination="Джал",
        time="14:00",
        date=today,
        seats=1,
        status="active",
    )
    db.add_all([pax1_trip, pax2_trip])
    db.commit()
    db.refresh(pax1_trip)
    db.refresh(pax2_trip)

    r1 = client.post(
        "/trip-requests/",
        headers=_headers(pax1),
        json={"trip_id": trip.id, "requester_trip_id": pax1_trip.id},
    )
    r2 = client.post(
        "/trip-requests/",
        headers=_headers(pax2),
        json={"trip_id": trip.id, "requester_trip_id": pax2_trip.id},
    )
    assert r1.status_code == 200 and r2.status_code == 200

    # Pending status must not leak driver_car_plate.
    st_pending = client.get(f"/trip-requests/status/{trip.id}", headers=_headers(pax1))
    assert st_pending.status_code == 200
    assert st_pending.json()["driver_car_plate"] is None

    statuses_pending = client.get("/trip-requests/statuses", headers=_headers(pax1))
    assert statuses_pending.status_code == 200
    assert statuses_pending.json()["items"][0]["driver_car_plate"] is None

    # Accepting pax1 reveals car_plate to pax1; pax2 stays pending & hidden.
    acc = client.patch(
        f"/trip-requests/{r1.json()['id']}",
        headers=_headers(driver),
        json={"status": "accepted"},
    )
    assert acc.status_code == 200
    assert acc.json()["driver_car_plate"] == "01KG999ABC"

    st_acc = client.get(f"/trip-requests/status/{trip.id}", headers=_headers(pax1))
    assert st_acc.json()["driver_car_plate"] == "01KG999ABC"

    # Completing the trip marks pax2's remaining pending request as declined.
    done = client.patch(
        f"/trips/{trip.id}/status",
        headers=_headers(driver),
        json={"status": "completed"},
    )
    assert done.status_code == 200
    st_pax2 = client.get(f"/trip-requests/status/{trip.id}", headers=_headers(pax2))
    assert st_pax2.json()["status"] == "declined"
    assert st_pax2.json()["driver_car_plate"] is None


def test_matches_validates_time_and_role(client, db):
    pax = _user(db, "+996555240001", "Пассажир Валидация")
    bad_time = client.get(
        "/trips/matches",
        headers=_headers(pax),
        params={"role": "passenger", "origin": "ЦУМ", "destination": "Джал", "time": "invalid"},
    )
    assert bad_time.status_code == 422

    bad_role = client.get(
        "/trips/matches",
        headers=_headers(pax),
        params={"role": "admin", "origin": "ЦУМ", "destination": "Джал", "time": "10:00"},
    )
    assert bad_role.status_code == 422
