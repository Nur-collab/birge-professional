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


def test_same_date_matches_do_not_wrap_midnight():
    from types import SimpleNamespace
    from trip_matching import match_trip_pair

    today = get_bishkek_today_str()
    late = SimpleNamespace(
        id=1,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        date=today,
        time="23:50",
        origin_lat=None,
        origin_lng=None,
        dest_lat=None,
        dest_lng=None,
        seats=3,
        seats_taken=0,
        status="active",
    )
    early = SimpleNamespace(
        id=2,
        role="passenger",
        origin="ЦУМ",
        destination="Джал",
        date=today,
        time="00:10",
        origin_lat=None,
        origin_lng=None,
        dest_lat=None,
        dest_lng=None,
        seats=1,
        seats_taken=0,
        status="active",
    )
    assert match_trip_pair(early, late).matched is False


def test_aud051_review_requires_completed_request_even_when_trip_completed(client, db):
    driver = _user(db, "+996555250001", "Водитель")
    pax1 = _user(db, "+996555250002", "Пассажир 1")
    pax2 = _user(db, "+996555250003", "Пассажир 2")
    today = get_bishkek_today_str()

    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Аламедин-1",
        destination="ЦУМ",
        time="09:00",
        date=today,
        seats=3,
        seats_taken=2,
        status="completed",
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    db.add_all([
        models.TripRequest(trip_id=trip.id, requester_id=pax1.id, driver_id=driver.id, status="completed"),
        models.TripRequest(trip_id=trip.id, requester_id=pax2.id, driver_id=driver.id, status="completed"),
    ])
    db.commit()

    # Co-passengers never had a direct TripRequest between each other.
    resp = client.post(
        "/reviews/",
        headers=_headers(pax1),
        json={"user_id": pax2.id, "trip_id": trip.id, "rating": 5, "text": "Попытка обхода"},
    )
    assert resp.status_code == 403


def test_aud052_deleted_and_blocked_users_return_404(client, db):
    viewer = _user(db, "+996555250011", "Зритель")
    blocked = _user(db, "+996555250012", "Заблокированный")
    blocked.is_blocked = True
    deleted_u = _user(db, "deleted_99999", "Удалённый пользователь")
    trip = models.Trip(
        user_id=blocked.id,
        role="driver",
        origin="Джал",
        destination="ЦУМ",
        time="10:00",
        date=get_bishkek_today_str(),
        seats=3,
        status="completed",
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    db.add(
        models.TripRequest(
            trip_id=trip.id,
            requester_id=viewer.id,
            driver_id=blocked.id,
            status="completed",
        )
    )
    db.commit()

    assert client.get(f"/users/{blocked.id}/public", headers=_headers(viewer)).status_code == 404
    assert client.get(f"/users/{blocked.id}", headers=_headers(viewer)).status_code == 404
    assert client.get(f"/users/{deleted_u.id}/public", headers=_headers(viewer)).status_code == 404
    assert client.get(f"/users/{deleted_u.id}", headers=_headers(viewer)).status_code == 404


def test_passenger_cannot_complete_linked_trip_before_driver_starts(client, db):
    driver = _user(db, "+996555250021", "Водитель")
    pax = _user(db, "+996555250022", "Пассажир")
    today = get_bishkek_today_str()

    drv_resp = client.post(
        "/trips/",
        headers=_headers(driver),
        json={"role": "driver", "origin": "Джал", "destination": "ЦУМ", "time": "12:00", "date": today, "seats": 3},
    )
    pax_resp = client.post(
        "/trips/",
        headers=_headers(pax),
        json={"role": "passenger", "origin": "Джал", "destination": "ЦУМ", "time": "12:00", "date": today, "seats": 1},
    )
    drv_id = drv_resp.json()["id"]
    pax_id = pax_resp.json()["id"]

    req = client.post(
        "/trip-requests/",
        headers=_headers(pax),
        json={"trip_id": drv_id, "requester_trip_id": pax_id},
    )
    assert req.status_code == 200
    assert (
        client.patch(
            f"/trip-requests/{req.json()['id']}",
            headers=_headers(driver),
            json={"status": "accepted"},
        ).status_code
        == 200
    )

    early_complete = client.patch(
        f"/trips/{pax_id}/status",
        headers=_headers(pax),
        json={"status": "completed"},
    )
    assert early_complete.status_code == 409

    assert (
        client.patch(
            f"/trips/{drv_id}/status",
            headers=_headers(driver),
            json={"status": "in_progress"},
        ).status_code
        == 200
    )
    late_complete = client.patch(
        f"/trips/{pax_id}/status",
        headers=_headers(pax),
        json={"status": "completed"},
    )
    assert late_complete.status_code == 200


def test_retention_ignores_empty_string_date_for_recent_trips(db, monkeypatch):
    from datetime import datetime, timezone
    import trip_maintenance

    user = _user(db, "+996555250031", "Ретеншн")
    recent_empty = models.Trip(
        user_id=user.id,
        role="driver",
        origin="Джал",
        destination="ЦУМ",
        time="10:00",
        date="",
        status="completed",
        origin_lat=42.87,
        origin_lng=74.59,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(recent_empty)
    db.commit()
    db.refresh(recent_empty)

    monkeypatch.setenv("RETENTION_ENABLED", "1")
    monkeypatch.setenv("RETENTION_GEODATA_DAYS", "30")
    stats = trip_maintenance.apply_data_retention(db)
    assert stats["cleared_trip_locations"] == 0
    db.expire_all()
    assert db.get(models.Trip, recent_empty.id).origin_lat == 42.87


def test_reminder_stops_retrying_after_max_attempts_or_permanent_error(db, monkeypatch):
    import asyncio
    from datetime import datetime, timezone
    import auth as auth_mod
    import trip_maintenance

    driver = _user(db, "+996555250041", "Водитель Бот")
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ала-Арча",
        destination="ЦУМ",
        time="14:00",
        date=get_bishkek_today_str(),
        status="scheduled",
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)

    for _ in range(trip_maintenance._MAX_REMINDER_ATTEMPTS):
        claimed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.query(models.Trip).filter(models.Trip.id == trip.id).update(
            {models.Trip.reminder_claimed_at: claimed_at}
        )
        db.commit()
        trip_maintenance._settle_reminder_claim(trip.id, claimed_at, delivered=False)

    db.expire_all()
    saved = db.get(models.Trip, trip.id)
    assert saved.reminder_sent is True
    assert saved.reminder_delivered_to is None

    # Permanent error marks individual recipient delivered cleanly without blocking completion.
    trip2 = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Джал",
        destination="ЦУМ",
        time="15:00",
        date=get_bishkek_today_str(),
        status="scheduled",
    )
    db.add(trip2)
    db.commit()
    db.refresh(trip2)
    claimed2 = datetime.now(timezone.utc).replace(tzinfo=None)
    trip2.reminder_claimed_at = claimed2
    db.commit()

    async def fake_blocked(chat_id, text, reply_markup=None):
        auth_mod._LAST_TELEGRAM_PERMANENT_ERROR.set(True)
        return False

    monkeypatch.setattr(auth_mod, "send_telegram_message", fake_blocked)
    ok = asyncio.run(
        trip_maintenance._deliver_reminder_messages(
            trip2.id,
            claimed2,
            [(123456, "hi", "driver", f"driver:{driver.id}")],
        )
    )
    assert ok is True
    db.expire_all()
    assert f"driver:{driver.id}" in db.get(models.Trip, trip2.id).reminder_delivered_to


def test_driver_quota_is_per_trip_date_and_refunds_on_cancel(client, db):
    from trip_locks import schedule_next_recurring_trip

    driver = _user(db, "+996555880001", "Квота Водитель")
    today = get_bishkek_today_str()
    tomorrow = (get_bishkek_now() + timedelta(days=1)).strftime("%Y-%m-%d")
    day_after = (get_bishkek_now() + timedelta(days=2)).strftime("%Y-%m-%d")

    def make_payload(target_date: str, time_str: str) -> dict:
        return {
            "role": "driver",
            "origin": "мкр. Асанбай",
            "destination": "ЦУМ (Центр)",
            "origin_lat": 42.824,
            "origin_lng": 74.6305,
            "dest_lat": 42.8757,
            "dest_lng": 74.6131,
            "time": time_str,
            "date": target_date,
            "seats": 3,
        }

    # 3 rides for tomorrow and 3 rides for day_after can all be scheduled today.
    for idx in range(3):
        r1 = client.post("/trips/", headers=_headers(driver), json=make_payload(tomorrow, f"0{idx + 7}:00"))
        assert r1.status_code == 200, r1.text
        r2 = client.post("/trips/", headers=_headers(driver), json=make_payload(day_after, f"0{idx + 7}:00"))
        assert r2.status_code == 200, r2.text

    # 4th ride for tomorrow is blocked even across another calendar day's quota.
    r_block = client.post("/trips/", headers=_headers(driver), json=make_payload(tomorrow, "12:00"))
    assert r_block.status_code == 400
    assert "Daily driver trip limit" in r_block.json()["detail"]

    # Today's quota is still untouched (0/3).
    created_today = []
    for idx in range(3):
        r_t = client.post("/trips/", headers=_headers(driver), json=make_payload(today, f"{idx + 10}:00"))
        assert r_t.status_code == 200, r_t.text
        created_today.append(r_t.json()["id"])
    assert client.post("/trips/", headers=_headers(driver), json=make_payload(today, "14:00")).status_code == 400

    # Cancelling one empty today trip refunds the slot.
    r_cancel = client.patch(
        f"/trips/{created_today[0]}/status",
        headers=_headers(driver),
        json={"status": "cancelled"},
    )
    assert r_cancel.status_code == 200, r_cancel.text
    r_replacement = client.post("/trips/", headers=_headers(driver), json=make_payload(today, "15:00"))
    assert r_replacement.status_code == 200, r_replacement.text

    # Recurring generator must respect the target date's 3/day cap.
    completed = db.get(models.Trip, created_today[1])
    completed.recurrence_days = "0,1,2,3,4,5,6"
    completed.status = "completed"
    db.commit()
    assert schedule_next_recurring_trip(db, completed, today) is None


def test_panic_alert_fails_closed_without_admin_chat_and_attaches_live_gps(client, db, monkeypatch):
    from live_locations import clear_trip_locations, set_live_location

    driver = _user(db, "+996555880002", "Паника Водитель")
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Асанбай",
        destination="ЦУМ",
        time="09:00",
        date=get_bishkek_today_str(),
        status="active",
        seats=3,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    monkeypatch.delenv("TELEGRAM_ADMIN_CHAT_ID", raising=False)
    res_missing = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))
    assert res_missing.status_code == 200
    assert res_missing.json() == {"sent": False, "reason": "admin_chat_missing"}

    # Reset 30s panic cooldown to verify live GPS attachment when admin chat exists.
    get_rate_limiter().reset_memory()
    set_live_location(trip.id, driver.id, name=driver.name, role="driver", lat=42.851234, lng=74.612345)
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "777888999")
    captured = {}

    class _Resp:
        status_code = 200

        def json(self):
            return {"ok": True}

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            captured.update(json or {})
            return _Resp()

    monkeypatch.setattr("routers.trips.httpx.AsyncClient", _Client)
    try:
        res_ok = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))
        assert res_ok.status_code == 200
        assert res_ok.json() == {"sent": True}
        assert "42.851234,74.612345" in captured.get("text", "")
    finally:
        clear_trip_locations(trip.id)


def test_admin_ban_clears_push_subscriptions_and_device_tokens(client, db, monkeypatch):
    import dependencies

    monkeypatch.setattr(dependencies, "_ADMIN_PHONES", {"996555880010"})
    admin = _user(db, "+996555880010", "Админ")
    target = _user(db, "+996555880011", "Нарушитель")
    db.add(models.PushSubscription(user_id=target.id, endpoint="https://push.example/1", endpoint_hash="hash-push-1", p256dh="k", auth="a"))
    db.add(models.PushDeviceToken(user_id=target.id, token="dummy_device", token_hash="hash_device", platform="android"))
    report = models.AbuseReport(
        reporter_id=admin.id,
        target_user_id=target.id,
        reason="spam",
        status="open",
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    res = client.patch(
        f"/admin/reports/{report.id}",
        headers=_headers(admin),
        json={"status": "resolved", "block_target": True},
    )
    assert res.status_code == 200, res.text
    assert db.query(models.PushSubscription).filter_by(user_id=target.id).count() == 0
    assert db.query(models.PushDeviceToken).filter_by(user_id=target.id).count() == 0


def test_pickup_plan_masks_other_passengers_personal_coordinates(client, db):
    driver = _user(db, "+996555880020", "Водитель")
    p1 = _user(db, "+996555880021", "Пассажир 1")
    p2 = _user(db, "+996555880022", "Пассажир 2")
    today = get_bishkek_today_str()
    d_trip = models.Trip(
        user_id=driver.id, role="driver", origin="Асанбай", destination="ЦУМ",
        origin_lat=42.8240, origin_lng=74.6305, dest_lat=42.8757, dest_lng=74.6131,
        time="09:00", date=today, seats=3, seats_taken=2, status="active",
    )
    t1 = models.Trip(
        user_id=p1.id, role="passenger", origin="Дом П1", destination="Работа П1",
        origin_lat=42.8280, origin_lng=74.6290, dest_lat=42.8750, dest_lng=74.6120,
        time="09:00", date=today, seats=1, status="matched",
    )
    t2 = models.Trip(
        user_id=p2.id, role="passenger", origin="Секретный адрес П2", destination="Офис П2",
        origin_lat=42.8290, origin_lng=74.6285, dest_lat=42.8745, dest_lng=74.6115,
        time="09:00", date=today, seats=1, status="matched",
    )
    db.add_all([d_trip, t1, t2])
    db.flush()
    db.add_all([
        models.TripRequest(trip_id=d_trip.id, requester_trip_id=t1.id, requester_id=p1.id, driver_id=driver.id, status="accepted"),
        models.TripRequest(trip_id=d_trip.id, requester_trip_id=t2.id, requester_id=p2.id, driver_id=driver.id, status="accepted"),
    ])
    db.commit()

    p1_res = client.get(f"/trips/{d_trip.id}/pickup-plan", headers=_headers(p1))
    assert p1_res.status_code == 200, p1_res.text
    pax_map = {p["user_id"]: p for s in p1_res.json()["stops"] for p in s["passengers"]}
    assert pax_map[p1.id]["origin_lat"] is not None
    assert pax_map[p2.id]["origin"] is None
    assert pax_map[p2.id]["origin_lat"] is None
    assert pax_map[p2.id]["dest_lat"] is None

    drv_res = client.get(f"/trips/{d_trip.id}/pickup-plan", headers=_headers(driver))
    assert drv_res.status_code == 200
    drv_pax_map = {p["user_id"]: p for s in drv_res.json()["stops"] for p in s["passengers"]}
    assert drv_pax_map[p2.id]["origin"] == "Секретный адрес П2"
    assert drv_pax_map[p2.id]["origin_lat"] is not None


def test_scheduled_trips_include_future_unaccepted_passenger_searches(client, db):
    passenger = _user(db, "+996555880030", "Будущий Пассажир")
    tomorrow = (get_bishkek_now() + timedelta(days=1)).strftime("%Y-%m-%d")
    search = models.Trip(
        user_id=passenger.id, role="passenger", origin="Джал", destination="ЦУМ",
        time="08:30", date=tomorrow, seats=1, status="scheduled",
    )
    db.add(search)
    db.commit()
    db.refresh(search)

    res = client.get("/users/me/scheduled-trips", headers=_headers(passenger))
    assert res.status_code == 200, res.text
    rows = [r for r in res.json() if r["trip_id"] == search.id]
    assert len(rows) == 1
    assert rows[0]["role"] == "passenger"
    assert rows[0]["driver"] is None


def test_review_rating_rounds_instead_of_truncating(client, db):
    driver = _user(db, "+996555880040", "Отличный Водитель")
    p1 = _user(db, "+996555880041", "Оценщик 1")
    p2 = _user(db, "+996555880042", "Оценщик 2")
    today = get_bishkek_today_str()
    trip = models.Trip(
        user_id=driver.id, role="driver", origin="Асанбай", destination="ЦУМ",
        time="09:00", date=today, status="completed", seats=3,
    )
    db.add(trip)
    db.flush()
    db.add_all([
        models.TripRequest(trip_id=trip.id, requester_id=p1.id, driver_id=driver.id, status="completed"),
        models.TripRequest(trip_id=trip.id, requester_id=p2.id, driver_id=driver.id, status="completed"),
        models.Review(user_id=driver.id, author_id=p1.id, author_name=p1.name, trip_id=trip.id, text="Норм", rating=4),
        models.Review(user_id=driver.id, author_id=p2.id, author_name=p2.name, trip_id=trip.id, text="Супер", rating=5),
    ])
    # Add a third completed reviewer so mean is (5+5+4)/3 = 4.666 -> 4.7 (not truncated 4.6!)
    p3 = _user(db, "+996555880043", "Оценщик 3")
    db.add(models.TripRequest(trip_id=trip.id, requester_id=p3.id, driver_id=driver.id, status="completed"))
    db.commit()

    r = client.post(
        "/reviews/",
        headers=_headers(p3),
        json={"user_id": driver.id, "trip_id": trip.id, "text": "Идеально", "rating": 5},
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(models.User, driver.id).trust_rating == pytest.approx(4.7)


def test_realtime_redacts_redis_credentials():
    from realtime import _redact_redis_target

    redacted = _redact_redis_target("rediss://default:super-secret-pw@red-123.oregon-redis.render.com:6379/0")
    assert redacted == "rediss://red-123.oregon-redis.render.com:6379"
    assert "super-secret-pw" not in redacted
    assert "default" not in redacted
    assert _redact_redis_target("redis://localhost") == "redis://localhost"


def test_push_service_blocks_cgnat_and_ipv4_mapped_addresses():
    import ipaddress
    from push_service import _is_disallowed_ip

    for blocked in (
        "100.64.0.1",
        "100.127.255.254",
        "::ffff:100.64.0.1",
        "::ffff:127.0.0.1",
        "169.254.169.254",
        "10.0.0.5",
        "192.0.2.1",
    ):
        assert _is_disallowed_ip(ipaddress.ip_address(blocked)) is True, blocked

    for allowed in ("142.250.190.78", "2001:4860:4860::8888"):
        assert _is_disallowed_ip(ipaddress.ip_address(allowed)) is False, allowed


def test_user_update_rejects_ciphertext_prefix_and_http_photo_urls(client, db):
    user = _user(db, "+996555880051", "Валидация")
    headers = _headers(user)

    r_enc = client.patch("/users/me", headers=headers, json={"payment_details": "enc:v1:forged-payload"})
    assert r_enc.status_code == 422

    r_http_photo = client.patch("/users/me", headers=headers, json={"photo": "http://example.com/a.jpg"})
    assert r_http_photo.status_code == 422

    r_http_car = client.patch("/users/me", headers=headers, json={"car_photo": "http://example.com/car.jpg"})
    assert r_http_car.status_code == 422

    r_ok = client.patch("/users/me", headers=headers, json={"payment_details": "MBank +996555880051"})
    assert r_ok.status_code == 200
    assert r_ok.json()["payment_details"] == "MBank +996555880051"


def test_strip_image_metadata_fails_closed_and_imgbb_rejects_http_url(client, db, monkeypatch):
    from routers.users import _strip_image_metadata

    with pytest.raises(ValueError):
        _strip_image_metadata(b"\xff\xd8\xff\xe1\x00\x50truncated", "image/jpeg")
    with pytest.raises(ValueError):
        _strip_image_metadata(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x10\x00IHDRtruncated", "image/png")
    with pytest.raises(ValueError):
        _strip_image_metadata(b"RIFF\x20\x00\x00\x00WEBPEXIF\x99\x00\x00\x00bad", "image/webp")

    user = _user(db, "+996555880052", "Фото")
    monkeypatch.setenv("IMGBB_API_KEY", "test-imgbb-key")
    bad_jpeg = b"\xff\xd8\xff\xe1\x00\x50truncated"
    res_bad = client.post(
        "/users/me/photo",
        headers=_headers(user),
        files={"file": ("bad.jpg", bad_jpeg, "image/jpeg")},
    )
    assert res_bad.status_code == 400

    class _HttpUrlResp:
        status_code = 200

        def json(self):
            return {"data": {"url": "http://i.ibb.co/demo/insecure.jpg"}}

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return _HttpUrlResp()

    monkeypatch.setattr("routers.users.httpx.AsyncClient", _FakeClient)
    valid_jpeg = b"\xff\xd8\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x11\x22\xff\xd9"
    res_http = client.post(
        "/users/me/photo",
        headers=_headers(user),
        files={"file": ("ok.jpg", valid_jpeg, "image/jpeg")},
    )
    assert res_http.status_code == 502


def test_panic_per_user_cooldown_vehicle_context_audit_and_ok_false(client, db, monkeypatch):
    driver = _user(db, "+996555880061", "Азамат Водитель")
    driver.car_model = "Toyota Camry"
    driver.car_color = "Белый"
    driver.car_plate = "01KG777ABC"
    passenger = _user(db, "+996555880062", "Айгуль Пассажир")
    trip = models.Trip(
        user_id=driver.id, role="driver", origin="мкр. Асанбай", destination="ЦУМ",
        time="09:00", date=get_bishkek_today_str(), status="in_progress", seats=3, seats_taken=1,
    )
    db.add(trip)
    db.flush()
    db.add(models.TripRequest(trip_id=trip.id, requester_id=passenger.id, driver_id=driver.id, status="accepted"))
    db.commit()

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "999111222")
    messages: list[str] = []
    ok_flag = {"value": True}

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"ok": ok_flag["value"]}

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            messages.append((json or {}).get("text", ""))
            return _FakeResp()

    monkeypatch.setattr("routers.trips.httpx.AsyncClient", _FakeClient)
    get_rate_limiter().reset_memory()

    r_driver = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))
    assert r_driver.status_code == 200
    assert r_driver.json() == {"sent": True}
    assert "ВОДИТЕЛЬ В ОПАСНОСТИ" in messages[-1]
    assert "01KG777ABC" in messages[-1]

    # Passenger on the SAME trip must NOT be silenced by driver's 30s cooldown.
    r_pax = client.post(f"/trips/{trip.id}/panic", headers=_headers(passenger))
    assert r_pax.status_code == 200
    assert r_pax.json() == {"sent": True}
    assert "ПАССАЖИР В ОПАСНОСТИ" in messages[-1]
    assert "Азамат Водитель" in messages[-1]
    assert "Toyota Camry" in messages[-1]
    assert "01KG777ABC" in messages[-1]

    # Second call from same passenger hits 429 and does NOT write a duplicate audit row.
    r_pax_dup = client.post(f"/trips/{trip.id}/panic", headers=_headers(passenger))
    assert r_pax_dup.status_code == 429
    panic_audits = db.query(models.AuditLog).filter(
        models.AuditLog.action == "trip.panic",
        models.AuditLog.entity_id == trip.id,
    ).all()
    assert len(panic_audits) == 2

    # Telegram 200 {"ok": false} must report delivery failure, never false sent=True.
    get_rate_limiter().reset_memory()
    ok_flag["value"] = False
    r_fail = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))
    assert r_fail.status_code == 200
    assert r_fail.json() == {"sent": False, "reason": "delivery_failed"}


def test_panic_on_passenger_own_trip_id_resolves_driver_car_and_rejects_malformed_ok(client, db, monkeypatch):
    driver = _user(db, "+996555880071", "Бакыт Водитель")
    driver.car_model = "Honda Fit"
    driver.car_color = "Серебристый"
    driver.car_plate = "01KG999ZZZ"
    passenger = _user(db, "+996555880072", "Динара Пассажир")
    today = get_bishkek_today_str()
    d_trip = models.Trip(
        user_id=driver.id, role="driver", origin="Асанбай", destination="ЦУМ",
        time="09:00", date=today, status="in_progress", seats=3, seats_taken=1,
    )
    p_trip = models.Trip(
        user_id=passenger.id, role="passenger", origin="Асанбай", destination="ЦУМ",
        time="09:00", date=today, status="matched", seats=1, seats_taken=0,
    )
    db.add_all([d_trip, p_trip])
    db.flush()
    db.add(models.TripRequest(
        trip_id=d_trip.id,
        requester_trip_id=p_trip.id,
        requester_id=passenger.id,
        driver_id=driver.id,
        status="accepted",
    ))
    db.commit()

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-token")
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "999111222")
    messages: list[str] = []
    payload_box = {"body": {"ok": True}}

    class _FakeResp:
        status_code = 200

        def json(self):
            return payload_box["body"]

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, headers=None):
            messages.append((json or {}).get("text", ""))
            return _FakeResp()

    monkeypatch.setattr("routers.trips.httpx.AsyncClient", _FakeClient)
    get_rate_limiter().reset_memory()

    r_ok = client.post(f"/trips/{p_trip.id}/panic", headers=_headers(passenger))
    assert r_ok.status_code == 200
    assert r_ok.json() == {"sent": True}
    assert "Бакыт Водитель" in messages[-1]
    assert "Honda Fit" in messages[-1]
    assert "01KG999ZZZ" in messages[-1]

    # Empty JSON dict {} (missing ok: true) must NOT be treated as delivered.
    get_rate_limiter().reset_memory()
    payload_box["body"] = {}
    r_bad = client.post(f"/trips/{p_trip.id}/panic", headers=_headers(passenger))
    assert r_bad.status_code == 200
    assert r_bad.json() == {"sent": False, "reason": "delivery_failed"}


def test_image_metadata_stripping_fail_closed_hardening():
    import struct
    from routers.users import _strip_jpeg_metadata, _strip_png_metadata, _strip_webp_metadata

    # JPEG: trailing bytes after EOI must be trimmed cleanly; non-0xFF pre-SOS must fail.
    clean_jpg = b"\xff\xd8\xff\xda\x00\x04\x00\x00\x11\x22\xff\xd9TRAILING_EXIF"
    assert _strip_jpeg_metadata(clean_jpg) == b"\xff\xd8\xff\xda\x00\x04\x00\x00\x11\x22\xff\xd9"
    with pytest.raises(ValueError):
        _strip_jpeg_metadata(b"\xff\xd8BAD\xff\xda\x00\x02\xff\xd9")

    # PNG: strips iCCP chunk and rejects files missing IEND.
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + b"\x00\x00\x00\x00"

    sig = b"\x89PNG\r\n\x1a\n"
    png_with_iccp = sig + _chunk(b"IHDR", b"\x00" * 13) + _chunk(b"iCCP", b"secret") + _chunk(b"IEND", b"")
    stripped_png = _strip_png_metadata(png_with_iccp)
    assert b"iCCP" not in stripped_png
    assert b"IEND" in stripped_png
    with pytest.raises(ValueError):
        _strip_png_metadata(sig + _chunk(b"IHDR", b"\x00" * 13))

    # WebP: strips ICCP chunk and rejects truncated VP8X.
    iccp_chunk = b"ICCP" + struct.pack("<I", 4) + b"prof"
    vp8_chunk = b"VP8 " + struct.pack("<I", 2) + b"\x00\x00"
    body = b"WEBP" + iccp_chunk + vp8_chunk
    webp = b"RIFF" + struct.pack("<I", len(body)) + body
    stripped_webp = _strip_webp_metadata(webp)
    assert b"ICCP" not in stripped_webp
    assert b"VP8 " in stripped_webp

    bad_vp8x_body = b"WEBP" + b"VP8X" + struct.pack("<I", 2) + b"\x00\x00"
    bad_webp = b"RIFF" + struct.pack("<I", len(bad_vp8x_body)) + bad_vp8x_body
    with pytest.raises(ValueError):
        _strip_webp_metadata(bad_webp)


def test_realtime_is_trip_participant_active_only_excludes_cancelled(client, db):
    import realtime

    driver = _user(db, "+996555880081", "Водитель")
    passenger = _user(db, "+996555880082", "Пассажир")
    trip = models.Trip(
        user_id=driver.id, role="driver", origin="Асанбай", destination="ЦУМ",
        time="09:00", date=get_bishkek_today_str(), status="in_progress", seats=3, seats_taken=0,
    )
    db.add(trip)
    db.flush()
    db.add(models.TripRequest(
        trip_id=trip.id, requester_id=passenger.id, driver_id=driver.id, status="declined",
    ))
    db.commit()

    assert realtime.is_trip_participant(db, trip.id, passenger.id, active_only=True) is False
    # Calling live location API as declined passenger must return 403.
    res = client.put(
        f"/trips/{trip.id}/location",
        headers=_headers(passenger),
        json={"lat": 42.8746, "lng": 74.607},
    )
    assert res.status_code == 403


def test_cache_and_live_location_errors_do_not_trip_rate_limiter_breaker(monkeypatch):
    import geo
    import live_locations
    from rate_limit import RateLimiter

    geo.reset_geo_cache()
    live_locations.reset_live_locations()

    class _CorruptClient:
        def get(self, _key):
            return "{not-valid-json"

        def smembers(self, _key):
            return {b"bad-uid", b"1"}

        def mget(self, _keys):
            return [b"{corrupt"]

        def srem(self, *_args):
            return 1

    limiter = RateLimiter(redis_url="")
    limiter._client = _CorruptClient()
    monkeypatch.setattr(geo, "get_rate_limiter", lambda: limiter)
    monkeypatch.setattr(live_locations, "get_rate_limiter", lambda: limiter)

    assert geo._cache_get("birge:geo:test") is None
    assert live_locations.get_live_locations(123) == []
    assert limiter._redis_fail_until == 0.0

    # Even a hard Redis transport failure in geo/live_locations must NOT trip RateLimiter.
    class _BrokenClient:
        def get(self, _key):
            raise ConnectionError("redis blip")

        def smembers(self, _key):
            raise ConnectionError("redis blip")

    limiter._client = _BrokenClient()
    assert geo._cache_get("birge:geo:test2") is None
    assert live_locations.get_live_locations(123) == []
    assert limiter._redis_fail_until == 0.0
    geo.reset_geo_cache()
    live_locations.reset_live_locations()


def test_geo_endpoints_close_db_before_external_lookup(client, db, monkeypatch):
    user = _user(db, "+996555880091", "Гео Юзер")
    closed_before_call = {"geocode": False, "reverse": False}

    import routers.trips as trips_router
    from sqlalchemy.orm import Session as _SASession

    close_count = {"n": 0}
    real_close = _SASession.close

    def _counting_close(self):
        close_count["n"] += 1
        return real_close(self)

    monkeypatch.setattr(_SASession, "close", _counting_close)

    async def _fake_forward(q, limit=5):
        closed_before_call["geocode"] = close_count["n"] > 0
        return [{"label": "ЦУМ", "lat": 42.876, "lng": 74.614, "source": "hub_cache"}]

    async def _fake_reverse(lat, lng):
        closed_before_call["reverse"] = close_count["n"] > 0
        return {"label": "ЦУМ", "lat": lat, "lng": lng, "source": "hub_cache"}

    monkeypatch.setattr(trips_router, "forward_geocode", _fake_forward)
    monkeypatch.setattr(trips_router, "reverse_geocode", _fake_reverse)

    close_count["n"] = 0
    r1 = client.get("/trips/geocode", params={"q": "ЦУМ"}, headers=_headers(user))
    assert r1.status_code == 200
    assert closed_before_call["geocode"] is True

    close_count["n"] = 0
    r2 = client.get("/trips/reverse-geocode", params={"lat": 42.876, "lng": 74.614}, headers=_headers(user))
    assert r2.status_code == 200
    assert closed_before_call["reverse"] is True


def test_sprint7_image_and_compare_digest_hardening(client, db, monkeypatch):
    import struct
    from routers.users import _strip_jpeg_metadata, _strip_webp_metadata
    import routers.bot as bot_router
    import routers.auth as auth_router

    # JPEG must truncate at the FIRST EOI after SOS header, dropping smuggled payload.
    smuggled = b"\xff\xd8\xff\xda\x00\x04\x00\x00\x11\x22\xff\xd9SMUGGLED\xff\xd9"
    assert _strip_jpeg_metadata(smuggled) == b"\xff\xd8\xff\xda\x00\x04\x00\x00\x11\x22\xff\xd9"

    # WebP declared_size < 12 must be rejected instead of falling back to len(content).
    vp8 = b"VP8 " + struct.pack("<I", 2) + b"\x00\x00"
    bad_webp = b"RIFF" + struct.pack("<I", 2) + b"WEBP" + vp8
    with pytest.raises(ValueError):
        _strip_webp_metadata(bad_webp)

    # Non-ASCII secret header bytes (decoded as latin-1 by ASGI) must fail closed (403), never 500.
    monkeypatch.setattr(bot_router, "TELEGRAM_WEBHOOK_SECRET", "top-secret")
    r_bot = client.post(
        "/bot/webhook",
        json={},
        headers={"X-Telegram-Bot-Api-Secret-Token": b"\xff\xfe\xfd"},
    )
    assert r_bot.status_code == 403

    monkeypatch.setattr(auth_router, "AUTH_PROXY_SECRET", "proxy-secret")
    from starlette.requests import Request as StarletteRequest

    req = StarletteRequest(
        {
            "type": "http",
            "method": "POST",
            "path": "/auth/refresh",
            "headers": [(b"x-auth-proxy-secret", "секрет".encode("utf-8"))],
        }
    )
    assert auth_router._from_auth_proxy(req) is False


def test_sprint7_reports_privacy_and_symmetry(client, db):
    reporter = _user(db, "+996555880101", "Жалобщик")
    target = _user(db, "+996555880102", "Цель")
    target.is_blocked = True
    trip = models.Trip(
        user_id=target.id,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        time="10:00",
        date="2026-12-25",
        status="active",
        seats=3,
    )
    db.add(trip)
    db.commit()

    # Non-participant on trip gets unified 404 (not 403).
    r_outsider = client.post(
        "/reports/",
        headers=_headers(reporter),
        json={"target_user_id": target.id, "trip_id": trip.id, "reason": "spam"},
    )
    assert r_outsider.status_code == 404

    # General report (trip_id=None) does not leak target name or block state.
    r_gen = client.post(
        "/reports/",
        headers=_headers(reporter),
        json={"target_user_id": target.id, "reason": "spam"},
    )
    assert r_gen.status_code == 200
    assert r_gen.json()["target_name"] is None
    assert r_gen.json()["target_is_blocked"] is False

    # Duplicate open general report returns 409.
    r_gen_dup = client.post(
        "/reports/",
        headers=_headers(reporter),
        json={"target_user_id": target.id, "reason": "other"},
    )
    assert r_gen_dup.status_code == 409

    # Open general report does not block a distinct trip-scoped report once participating.
    db.add(
        models.TripRequest(
            trip_id=trip.id,
            requester_id=reporter.id,
            driver_id=target.id,
            status="accepted",
            created_at="2026-12-22",
        )
    )
    db.commit()
    r_trip = client.post(
        "/reports/",
        headers=_headers(reporter),
        json={"target_user_id": target.id, "trip_id": trip.id, "reason": "no_show"},
    )
    assert r_trip.status_code == 200


def test_sprint7_active_trip_scheduled_sort_and_funnel_retention(client, db, monkeypatch):
    from datetime import timedelta
    from time_utils import get_bishkek_now, get_bishkek_today_str
    import trip_maintenance

    today = get_bishkek_today_str()
    tomorrow = (get_bishkek_now().date() + timedelta(days=1)).isoformat()
    driver = _user(db, "+996555880111", "Водитель Будущее")
    pax = _user(db, "+996555880112", "Пассажир Сегодня")

    future_matched = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Ошский",
        destination="Аламедин",
        time="11:00",
        date=tomorrow,
        status="matched",
        seats=2,
        seats_taken=2,
    )
    today_pax = models.Trip(
        user_id=pax.id,
        role="passenger",
        origin="ЦУМ",
        destination="Политех",
        time="12:00",
        date=today,
        status="active",
        seats=1,
    )
    db.add_all([future_matched, today_pax])
    db.commit()
    db.add(
        models.TripRequest(
            trip_id=future_matched.id,
            requester_id=pax.id,
            driver_id=driver.id,
            status="accepted",
            created_at=today,
        )
    )
    # Scheduled driver trip with NULL time must not raise TypeError during sort.
    db.add_all(
        [
            models.Trip(
                user_id=driver.id,
                role="driver",
                origin="А",
                destination="Б",
                time=None,
                date=tomorrow,
                status="scheduled",
                seats=3,
            ),
            models.Trip(
                user_id=driver.id,
                role="driver",
                origin="В",
                destination="Г",
                time="09:00",
                date=tomorrow,
                status="scheduled",
                seats=3,
            ),
        ]
    )
    db.commit()

    r_active = client.get("/users/me/active-trip", headers=_headers(pax))
    assert r_active.status_code == 200
    assert r_active.json()["found"] is True
    assert r_active.json()["trip_id"] == today_pax.id

    r_sched = client.get("/users/me/scheduled-trips", headers=_headers(driver))
    assert r_sched.status_code == 200
    assert len(r_sched.json()) >= 2

    # Funnel retention deletes only events older than RETENTION_FUNNEL_DAYS.
    monkeypatch.setenv("RETENTION_ENABLED", "true")
    old_day = (get_bishkek_now().date() - timedelta(days=100)).isoformat()
    recent_day = (get_bishkek_now().date() - timedelta(days=10)).isoformat()
    db.add_all(
        [
            models.FunnelEvent(stage="search", role="passenger", actor_hash="a", day=old_day),
            models.FunnelEvent(stage="search", role="passenger", actor_hash="b", day=recent_day),
        ]
    )
    db.commit()
    stats = trip_maintenance.apply_data_retention(db)
    assert stats["deleted_funnel_events"] == 1
    assert db.query(models.FunnelEvent).filter_by(day=recent_day).count() == 1


def test_sprint7_realtime_release_retries_and_broadcast_timeout():
    import asyncio
    import realtime

    class FlakyRedis:
        def __init__(self):
            self.calls = 0

        def eval(self, *_args):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("transient blip")
            return 1

    redis_stub = FlakyRedis()
    limiter = realtime.WSConnectionLimiter(redis_client=redis_stub)
    limiter.release("trip-1", 42)
    assert redis_stub.calls == 2

    class SlowSocket:
        async def send_text(self, _msg):
            await asyncio.sleep(10)

    class FastSocket:
        def __init__(self):
            self.received = []

        async def send_text(self, msg):
            self.received.append(msg)

    async def _run():
        mgr = realtime.ConnectionManager(limiter=realtime.WSConnectionLimiter())
        slow = SlowSocket()
        fast = FastSocket()
        mgr.active_connections["t-timeout"] = [slow, fast]
        mgr._socket_users[slow] = 1
        mgr._socket_users[fast] = 2
        orig_wait = asyncio.wait_for

        async def _short_wait(coro, timeout=None):
            return await orig_wait(coro, timeout=0.05)

        import unittest.mock as mock

        with mock.patch("realtime.asyncio.wait_for", side_effect=_short_wait):
            await mgr.broadcast('{"ok":true}', "t-timeout")
        assert fast.received == ['{"ok":true}']
        assert slow not in mgr.active_connections.get("t-timeout", [])

    asyncio.run(_run())


def test_sprint9_multiscan_jpeg_and_missing_eoi_rejected():
    from routers.users import _strip_jpeg_metadata

    # Multi-scan JPEG with APP1 EXIF between SOS #1 and SOS #2, plus byte-stuffed 0xFF 0x00.
    exif = b"\xff\xe1\x00\x08EXIF12"
    sos1 = b"\xff\xda\x00\x04\x00\x00\x11\xff\x00\x22"
    sos2 = b"\xff\xda\x00\x04\x00\x00\x33\x44"
    multiscan = b"\xff\xd8" + sos1 + exif + sos2 + b"\xff\xd9TRAILING"
    cleaned = _strip_jpeg_metadata(multiscan)
    assert b"EXIF" not in cleaned
    assert b"\xff\x00" in cleaned
    assert sos2 in cleaned
    assert cleaned.endswith(b"\xff\xd9")
    assert b"TRAILING" not in cleaned

    # Missing EOI must fail closed.
    with pytest.raises(ValueError):
        _strip_jpeg_metadata(b"\xff\xd8" + sos1)


def test_sprint9_single_use_tickets_and_readonly_telegram_lookup(client, db):
    import auth as auth_service

    auth_service.reset_consumed_tickets()
    ws_t = auth_service.create_ws_ticket(user_id=7, trip_id=12, token_version=0)
    assert auth_service.consume_ticket_jti(ws_t, "ws") is True
    assert auth_service.consume_ticket_jti(ws_t, "ws") is False

    sse_t = auth_service.create_sse_ticket(user_id=7, stream="driver", target_id=7, token_version=0)
    assert auth_service.consume_ticket_jti(sse_t, "sse") is True
    assert auth_service.consume_ticket_jti(sse_t, "sse") is False

    # Legacy TelegramBinding with phone_normalized IS NULL must stay unmodified (no hidden commit).
    row = models.TelegramBinding(
        phone="+996555770011",
        phone_normalized=None,
        chat_id=99887766,
    )
    db.add(row)
    db.commit()
    assert auth_service.get_telegram_chat_id("+996555770011", db) == 99887766
    db.refresh(row)
    assert row.phone_normalized is None


def test_sprint9_push_creds_trip_transitions_inquiries_cap_and_panic_release(client, db, monkeypatch):
    import push_service
    import routers.trips as trips_router
    from rate_limit import get_rate_limiter

    with pytest.raises(ValueError):
        push_service.validate_push_endpoint("https://user:pass@push.example.com/sub")

    driver = _user(db, "+996555990101", "Водитель S9")
    driver.seats = 2
    pax = _user(db, "+996555990102", "Пассажир S9")
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        time="10:00",
        date="2099-01-01",
        status="active",
        seats=2,
        seats_taken=0,
    )
    db.add(trip)
    db.commit()

    # active -> matched blocked with 0 passengers
    r_empty_match = client.patch(
        f"/trips/{trip.id}/status",
        json={"status": "matched"},
        headers=_headers(driver),
    )
    assert r_empty_match.status_code == 409

    # matched -> active blocked when seats_taken >= seats
    trip.status = "matched"
    trip.seats_taken = 2
    db.commit()
    r_reopen = client.patch(
        f"/trips/{trip.id}/status",
        json={"status": "active"},
        headers=_headers(driver),
    )
    assert r_reopen.status_code == 409

    # Inquiries thread cap <= 50 for owner
    askers = [
        models.User(name=f"Asker {i}", phone=f"+996555991{i:03d}")
        for i in range(55)
    ]
    db.add_all(askers)
    db.flush()
    db.add_all(
        [
            models.TripInquiry(trip_id=trip.id, asker_id=a.id, sender_id=a.id, text=f"q{i}")
            for i, a in enumerate(askers)
        ]
    )
    db.commit()
    r_inq = client.get(f"/trips/{trip.id}/inquiries", headers=_headers(driver))
    assert r_inq.status_code == 200
    assert len(r_inq.json()["threads"]) == 50

    # Panic cooldown released on Telegram delivery failure (allows immediate retry)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token")
    monkeypatch.setenv("TELEGRAM_ADMIN_CHAT_ID", "12345")
    get_rate_limiter().release_sync(f"trip:panic:cooldown:{trip.id}:{driver.id}")

    class FakeResp:
        status_code = 502

        def json(self):
            return {"ok": False}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return FakeResp()

    monkeypatch.setattr(trips_router.httpx, "AsyncClient", FakeAsyncClient)
    r1 = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))
    assert r1.status_code == 200 and r1.json() == {"sent": False, "reason": "delivery_failed"}
    r2 = client.post(f"/trips/{trip.id}/panic", headers=_headers(driver))
    assert r2.status_code == 200 and r2.json() == {"sent": False, "reason": "delivery_failed"}

    # Ensure RateLimiter keeps active blocked key under 2049-key spray
    lim = get_rate_limiter()
    assert lim.hit_sync("attacker-ip", 1, 60) is True
    assert lim.hit_sync("attacker-ip", 1, 60) is False
    for idx in range(2100):
        lim.hit_sync(f"noise-{idx}", 10, 60)
    assert lim.hit_sync("attacker-ip", 1, 60) is False

    # resolve_coords rejects booleans and NaN
    import geo

    assert geo.resolve_coords("", True, False) is None
    assert geo.resolve_coords("", float("nan"), 74.6) is None

    # Unused pax reference kept clean
    assert pax.id > 0


def test_sprint9_legacy_prune_preserves_reported_trips(db, monkeypatch):
    from datetime import datetime, timedelta, timezone
    import trip_maintenance

    monkeypatch.setenv("RETENTION_ENABLED", "false")
    driver = _user(db, "+996555990201", "Водитель Report")
    reporter = _user(db, "+996555990202", "Жалобщик Report")
    old_date = (datetime.now(timezone.utc).date() - timedelta(days=30)).isoformat()
    reported_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        time="09:00",
        date=old_date,
        status="cancelled",
        seats=3,
    )
    unreported_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        time="10:00",
        date=old_date,
        status="cancelled",
        seats=3,
    )
    db.add_all([reported_trip, unreported_trip])
    db.flush()
    db.add(
        models.AbuseReport(
            reporter_id=reporter.id,
            target_user_id=driver.id,
            trip_id=reported_trip.id,
            reason="no_show",
            status="open",
        )
    )
    db.commit()
    reported_id = reported_trip.id
    unreported_id = unreported_trip.id

    stats = trip_maintenance.cleanup_stale_trips(db)
    assert stats["pruned_legacy_trips"] >= 1
    assert db.get(models.Trip, reported_id) is not None
    assert db.get(models.Trip, unreported_id) is None


def _assert_error_headers(
    response, request_id=None, *, no_store=False, hsts=False
):
    assert response.headers.get("X-Request-ID")
    if request_id is not None:
        assert response.headers["X-Request-ID"] == request_id
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "geolocation=(self)" in response.headers["Permissions-Policy"]
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    if no_store:
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["Pragma"] == "no-cache"
    if hsts:
        assert response.headers["Strict-Transport-Security"] == (
            "max-age=31536000; includeSubDomains"
        )


def test_sprint10_body_size_limit_middleware(client):
    # Invalid Content-Length header returns 400 with baseline headers.
    bad_cl = client.post(
        "/auth/login-password",
        content=b"{}",
        headers={
            "Content-Type": "application/json",
            "Content-Length": "abc",
            "X-Request-ID": "req-400",
        },
    )
    assert bad_cl.status_code == 400
    _assert_error_headers(bad_cl, "req-400", no_store=True)

    # Oversized default route payload returns 413 immediately.
    too_big = client.post(
        "/auth/login-password",
        content=b"x" * (1024 * 1024 + 16),
        headers={"Content-Type": "application/json", "X-Request-ID": "req-413"},
    )
    assert too_big.status_code == 413
    _assert_error_headers(too_big, "req-413", no_store=True)

    # Photo upload path permits payloads up to 6 MB past middleware (reaches auth -> 401).
    photo_5_1mb = (
        b"--test\r\n"
        b'Content-Disposition: form-data; name="file"; filename="a.jpg"\r\n'
        b"Content-Type: image/jpeg\r\n\r\n"
        + b"a" * (5 * 1024 * 1024 + 64 * 1024)
        + b"\r\n--test--\r\n"
    )
    photo_resp = client.post(
        "/users/me/photo",
        content=photo_5_1mb,
        headers={"Content-Type": "multipart/form-data; boundary=test"},
    )
    assert photo_resp.status_code == 401

    # Photo upload path above 6 MB is rejected by middleware with 413.
    photo_too_big = client.post(
        "/users/me/photo",
        content=b"a" * (6 * 1024 * 1024 + 64),
        headers={"Content-Type": "multipart/form-data; boundary=test"},
    )
    assert photo_too_big.status_code == 413
    _assert_error_headers(photo_too_big, no_store=True)

    # Chunked request without Content-Length exceeding 1 MB returns 413.
    def _chunk_stream():
        chunk = b"z" * (256 * 1024)
        for _ in range(5):
            yield chunk

    chunked_resp = client.post(
        "/auth/login-password",
        content=_chunk_stream(),
        headers={"Content-Type": "application/json"},
    )
    assert chunked_resp.status_code == 413
    _assert_error_headers(chunked_resp, no_store=True)


def test_sprint10_unhandled_error_keeps_security_headers_and_request_id(
    client, monkeypatch
):
    async def boom():
        raise RuntimeError("boom")

    monkeypatch.setattr(main, "IS_PRODUCTION", True)
    original_routes = list(main.app.router.routes)
    main.app.add_api_route("/__test_unhandled", boom, methods=["GET"])
    failing_client = TestClient(main.app, raise_server_exceptions=False)
    try:
        response = failing_client.get(
            "/__test_unhandled",
            headers={"X-Request-ID": "req-500", "Authorization": "Bearer test"},
        )
        generated = failing_client.get("/__test_unhandled")
    finally:
        failing_client.close()
        main.app.router.routes[:] = original_routes

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal Server Error"}
    _assert_error_headers(response, "req-500", no_store=True, hsts=True)
    assert generated.status_code == 500
    _assert_error_headers(generated, hsts=True)


def test_sprint10_unhandled_error_keeps_cors_headers(client, monkeypatch):
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse
    from starlette.requests import Request

    async def boom():
        raise RuntimeError("boom")

    def _cors_headers(response):
        return {
            header: response.headers.get(header)
            for header in (
                "Access-Control-Allow-Origin",
                "Access-Control-Allow-Credentials",
                "Access-Control-Expose-Headers",
                "Vary",
            )
        }

    def _check_parity(origins, origin_regex, test_origins):
        probe = FastAPI()

        @probe.get("/health")
        def probe_health():
            return {"status": "ok"}

        probe.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_origin_regex=origin_regex,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=main._CORS_EXPOSE_HEADERS,
        )
        probe_client = TestClient(probe)
        try:
            for origin in test_origins:
                headers = {"Origin": origin} if origin else {}
                normal = probe_client.get("/health", headers=headers)
                response = JSONResponse(
                    status_code=500, content={"detail": "Internal Server Error"}
                )
                scope = {
                    "type": "http",
                    "headers": [(b"origin", origin.encode())] if origin else [],
                }
                main._apply_cors_headers(Request(scope), response)
                assert _cors_headers(response) == _cors_headers(normal), origin
        finally:
            probe_client.close()

    allowed_origin = main.ALLOWED_ORIGINS[0]
    cases = [
        {"Origin": allowed_origin},
        {"Origin": "https://evil.example"},
        {},
    ]
    original_routes = list(main.app.router.routes)
    main.app.add_api_route("/__test_unhandled", boom, methods=["GET"])
    failing_client = TestClient(main.app, raise_server_exceptions=False)
    try:
        for headers in cases:
            normal = client.get("/health", headers=headers)
            failing = failing_client.get("/__test_unhandled", headers=headers)
            assert normal.status_code == 200
            assert failing.status_code == 500
            assert _cors_headers(failing) == _cors_headers(normal), headers
        monkeypatch.setattr(main, "ALLOWED_ORIGINS", ["https://exact.example"])
        monkeypatch.setattr(
            main, "ALLOWED_ORIGIN_REGEX", r"https://.*\.vercel\.app"
        )
        _check_parity(
            ["https://exact.example"],
            r"https://.*\.vercel\.app",
            ["https://exact.example", "https://preview.vercel.app", "https://evil.example", None],
        )
        monkeypatch.setattr(main, "ALLOWED_ORIGINS", ["*"])
        monkeypatch.setattr(main, "ALLOWED_ORIGIN_REGEX", None)
        _check_parity(["*"], None, ["https://any.example", None])
    finally:
        failing_client.close()
        main.app.router.routes[:] = original_routes


def test_sprint10_phone_normalized_lookup_without_like(db, client):
    from sqlalchemy import event

    legacy = models.User(name="Legacy", phone="555123456", is_verified=True)
    db.add(legacy)
    db.commit()
    db.refresh(legacy)
    assert legacy.phone_normalized == "996555123456"

    executed_sql: list[str] = []

    def _capture_sql(_conn, _cursor, statement, _params, _ctx, _many):
        executed_sql.append(statement)

    event.listen(database.engine, "before_cursor_execute", _capture_sql)
    try:
        found = auth.find_user_by_phone(
            db, "+996555123456", "+996 555 123 456", "996555123456"
        )
    finally:
        event.remove(database.engine, "before_cursor_execute", _capture_sql)

    assert found is not None and found.id == legacy.id
    assert all("LIKE" not in stmt.upper() for stmt in executed_sql)

    # Deleting account scrubs phone_normalized to None.
    del_resp = client.delete("/users/me", headers=_headers(legacy))
    assert del_resp.status_code == 200
    db.refresh(legacy)
    assert legacy.phone_normalized is None


def test_sprint10_review_author_name_collision_and_full_export(client, db):
    driver = _user(db, "+996555880001", "Водитель S10")
    new_aybek = _user(db, "+996555880002", "Айбек")
    new_aybek.email = "aybek@example.com"
    other = _user(db, "+996555880003", "Другой")
    db.commit()

    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        time="10:00",
        date="2026-12-20",
        status="completed",
        seats=3,
        seats_taken=1,
    )
    db.add(trip)
    db.flush()

    # Anonymized review from an unrelated deleted user who had the same name "Айбек".
    db.add(
        models.Review(
            user_id=driver.id,
            author_id=None,
            author_name="Айбек",
            trip_id=trip.id,
            text="Old review",
            rating=4,
        )
    )
    db.add(
        models.TripRequest(
            trip_id=trip.id,
            requester_id=new_aybek.id,
            driver_id=driver.id,
            status="completed",
        )
    )
    db.add_all(
        [
            models.TripInquiry(
                trip_id=trip.id,
                asker_id=new_aybek.id,
                sender_id=new_aybek.id,
                text="Есть место?",
            ),
            models.TripInquiry(
                trip_id=trip.id,
                asker_id=other.id,
                sender_id=other.id,
                text="Чужой вопрос",
            ),
            models.AbuseReport(
                reporter_id=new_aybek.id,
                target_user_id=driver.id,
                trip_id=trip.id,
                reason="rude_behavior",
                details="Грубил",
                status="open",
                admin_note="internal-secret-note",
            ),
        ]
    )
    db.commit()

    # Must NOT collide with anonymized review having same author_name.
    r_rev = client.post(
        "/reviews/",
        json={"user_id": driver.id, "trip_id": trip.id, "rating": 5, "text": "Отлично"},
        headers=_headers(new_aybek),
    )
    assert r_rev.status_code == 200

    # Export includes email, only own trip_inquiries, and reports_submitted without admin_note.
    exp = client.get("/users/me/export", headers=_headers(new_aybek))
    assert exp.status_code == 200
    body = exp.json()
    assert body["email"] == "aybek@example.com"
    assert [i["text"] for i in body["trip_inquiries"]] == ["Есть место?"]
    assert len(body["reports_submitted"]) == 1
    assert body["reports_submitted"][0]["reason"] == "rude_behavior"
    assert "admin_note" not in body["reports_submitted"][0]


def test_sprint10_push_client_pool_and_worker_publish_only():
    import asyncio
    import push_service
    import realtime
    from tests.redis_stub import RedisStub

    async def _run_pool():
        wp1 = push_service._get_web_push_client()
        wp2 = push_service._get_web_push_client()
        f1 = push_service._get_fcm_client()
        f2 = push_service._get_fcm_client()
        assert wp1 is wp2
        assert f1 is f2
        assert not wp1.is_closed and not f1.is_closed
        await push_service.close_push_clients()
        assert wp1.is_closed and f1.is_closed

    asyncio.run(_run_pool())

    with RedisStub() as stub:
        async def _run_worker_pub():
            await realtime.start_realtime(stub.url, subscribe=False)
            assert realtime._publish_client is not None
            assert realtime._listener_thread is None
            await realtime.publish_driver_event(999, '{"ping":true}')
            await realtime.stop_realtime()
            assert realtime._publish_client is None

        asyncio.run(_run_worker_pub())


def test_sprint11_body_limit_smuggling_and_unauth_chunked_photo(client):
    # Underscore or signed Content-Length rejected with 400.
    for bad_val in ("1_000", "+5", "-1"):
        r = client.post(
            "/auth/login-password",
            content=b"{}",
            headers={"Content-Type": "application/json", "Content-Length": bad_val},
        )
        assert r.status_code == 400

    # Conflicting Content-Length and Transfer-Encoding rejected with 400.
    r_te = client.post(
        "/auth/login-password",
        content=b"{}",
        headers={
            "Content-Type": "application/json",
            "Content-Length": "2",
            "Transfer-Encoding": "chunked",
        },
    )
    assert r_te.status_code == 400

    # Duplicate differing Content-Length headers rejected via raw ASGI scope.
    import asyncio
    import main as app_main

    sent_messages = []

    async def _raw_dup():
        mw = app_main.BodySizeLimitMiddleware(app=None)
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/auth/login-password",
            "headers": [
                (b"content-length", b"2"),
                (b"content-length", b"9999999"),
            ],
        }

        async def _recv():
            return {"type": "http.request", "body": b"{}", "more_body": False}

        async def _send(msg):
            sent_messages.append(msg)

        await mw(scope, _recv, _send)

    asyncio.run(_raw_dup())
    assert sent_messages[0]["status"] == 400

    # Unauthenticated chunked photo upload rejected immediately with 401 before buffering.
    def _huge_gen():
        raise AssertionError("body stream must not be read before auth")
        yield b""

    r_unauth_photo = client.post(
        "/users/me/photo",
        content=_huge_gen(),
        headers={"Content-Type": "multipart/form-data; boundary=test"},
    )
    assert r_unauth_photo.status_code == 401


def test_sprint11_export_hides_unaccepted_trips_and_admin_full_phone(client, db):
    import dependencies

    driver = _user(db, "+996555710001", "Водитель S11")
    driver.car_plate = "01KG999ZZZ"
    pax = _user(db, "+996555710002", "Пассажир S11")
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Секретный подъезд 1",
        destination="Секретный дом 2",
        origin_lat=42.87,
        origin_lng=74.60,
        dest_lat=42.84,
        dest_lng=74.59,
        time="09:00",
        date="2099-01-01",
        status="scheduled",
        seats=3,
    )
    db.add(trip)
    db.flush()
    req = models.TripRequest(
        trip_id=trip.id,
        requester_id=pax.id,
        driver_id=driver.id,
        status="declined",
    )
    db.add(req)
    db.commit()

    exp_declined = client.get("/users/me/export", headers=_headers(pax)).json()
    assert exp_declined["trips"] == []

    req.status = "accepted"
    db.commit()
    exp_accepted = client.get("/users/me/export", headers=_headers(pax)).json()
    assert [t["id"] for t in exp_accepted["trips"]] == [trip.id]

    # Full normalized phone comparison for admin allowlist (no 9-digit suffix spoof).
    assert dependencies._normalize_phone_for_admin("+996555000001") == "996555000001"
    assert dependencies._normalize_phone_for_admin("+7996555000001") != "996555000001"


def test_sprint11_nat64_scheduled_matched_rate_dup_and_in_progress_delete(client, db):
    import ipaddress
    from fastapi import HTTPException
    import push_service
    from trip_locks import cancel_user_open_trips_and_bookings

    # NAT64 well-known prefix must be blocked by SSRF guard.
    assert push_service._is_disallowed_ip(ipaddress.ip_address("64:ff9b::127.0.0.1")) is True
    assert push_service._is_disallowed_ip(ipaddress.ip_address("64:ff9b:1::10.0.0.1")) is True

    # scheduled -> matched blocked when seats_taken == 0.
    driver = _user(db, "+996555720001", "Водитель S11B")
    pax = _user(db, "+996555720002", "Пассажир S11B")
    trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="ЦУМ",
        destination="Джал",
        time="10:00",
        date="2099-01-01",
        status="scheduled",
        seats=3,
        seats_taken=0,
    )
    db.add(trip)
    db.commit()
    r_match = client.patch(
        f"/trips/{trip.id}/status",
        json={"status": "matched"},
        headers=_headers(driver),
    )
    assert r_match.status_code == 409

    # Duplicate keys in hit_many_sync must be deduplicated so limit cannot be bypassed.
    lim = get_rate_limiter()
    lim.reset_memory()
    assert lim.hit_many_sync([("dup-k", 2, 60), ("dup-k", 2, 60)]) is True
    assert lim.hit_many_sync([("dup-k", 2, 60), ("dup-k", 2, 60)]) is True
    assert lim.hit_many_sync([("dup-k", 2, 60), ("dup-k", 2, 60)]) is False

    # cancel_user_open_trips_and_bookings re-checks in_progress when reject_in_progress=True.
    trip.status = "in_progress"
    trip.seats_taken = 1
    db.add(
        models.TripRequest(
            trip_id=trip.id,
            requester_id=pax.id,
            driver_id=driver.id,
            status="accepted",
        )
    )
    db.commit()
    with pytest.raises(HTTPException) as exc_info:
        cancel_user_open_trips_and_bookings(
            db, pax, "2099-01-01", reject_in_progress=True
        )
    assert exc_info.value.status_code == 409


def test_sprint12_telegram_429_retry_after_and_backoff(db, monkeypatch):
    import asyncio
    import time
    from datetime import datetime, timezone
    import auth as auth_mod
    import trip_maintenance

    class _FakeResp:
        def __init__(self, status_code, body=None, headers=None):
            self.status_code = status_code
            self._body = body or {}
            self.headers = headers or {}

        def json(self):
            return self._body

    queue: list[_FakeResp] = []

    class _FakeClient:
        async def post(self, url, json=None, timeout=None):
            return queue.pop(0)

    monkeypatch.setattr(auth_mod, "TELEGRAM_BOT_TOKEN", "fake-token")
    monkeypatch.setattr(auth_mod, "_get_telegram_http_client", lambda: _FakeClient())

    trip_maintenance.reset_reminder_backoff()
    try:
        queue.extend([
            _FakeResp(429, {"ok": False, "parameters": {"retry_after": 2}}),
            _FakeResp(429, {}, {"Retry-After": "999"}),
            _FakeResp(429, {}, {"Retry-After": "0"}),
        ])

        async def _check_clamps():
            assert await auth_mod.send_telegram_message(111, "hi") is False
            assert auth_mod.consume_telegram_retry_after() == 2.0
            assert await auth_mod.send_telegram_message(111, "hi") is False
            assert auth_mod.consume_telegram_retry_after() == 120.0
            assert await auth_mod.send_telegram_message(111, "hi") is False
            assert auth_mod.consume_telegram_retry_after() == 1.0

        asyncio.run(_check_clamps())

        driver = _user(db, "+996555730001", "Водитель S12")
        trip = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="Асанбай",
            destination="ЦУМ",
            time="14:00",
            date=get_bishkek_today_str(),
            status="scheduled",
        )
        db.add(trip)
        db.commit()
        db.refresh(trip)

        claimed = datetime.now(timezone.utc).replace(tzinfo=None)
        trip.reminder_claimed_at = claimed
        db.commit()

        sleeps: list[float] = []

        async def _fake_sleep(secs):
            sleeps.append(secs)

        monkeypatch.setattr(trip_maintenance.asyncio, "sleep", _fake_sleep)
        queue.extend([
            _FakeResp(429, {"ok": False, "parameters": {"retry_after": 2}}),
            _FakeResp(200, {"ok": True}),
        ])
        ok = asyncio.run(
            trip_maintenance._deliver_reminder_messages(
                trip.id,
                claimed,
                [(222, "msg", "driver", f"driver:{driver.id}")],
            )
        )
        assert ok is True
        assert sleeps == [2.0]
        db.expire_all()
        assert f"driver:{driver.id}" in db.get(models.Trip, trip.id).reminder_delivered_to

        # Large retry_after (>10s) pauses loop without sleeping inline and defers batch.
        trip2 = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="Джал",
            destination="ЦУМ",
            time="16:00",
            date=get_bishkek_today_str(),
            status="scheduled",
        )
        db.add(trip2)
        db.commit()
        db.refresh(trip2)
        claimed2 = datetime.now(timezone.utc).replace(tzinfo=None)
        trip2.reminder_claimed_at = claimed2
        db.commit()

        sleeps.clear()
        queue.append(_FakeResp(429, {"ok": False, "parameters": {"retry_after": 30}}))
        ok2 = asyncio.run(
            trip_maintenance._deliver_reminder_messages(
                trip2.id,
                claimed2,
                [(222, "msg1", "driver", f"driver:{driver.id}")],
            )
        )
        assert ok2 is False
        assert sleeps == []
        assert trip_maintenance._reminder_rate_limit_until > time.monotonic() + 20.0
    finally:
        trip_maintenance.reset_reminder_backoff()


def test_sprint12_geo_singleflight_env_urls_and_429_backoff(monkeypatch):
    import asyncio
    import geo

    geo.reset_geo_cache()
    try:
        monkeypatch.delenv("GEO_DISABLE_NOMINATIM_PACE", raising=False)
        monkeypatch.delenv("NOMINATIM_BASE_URL", raising=False)
        assert geo._should_pace_nominatim() is True
        monkeypatch.setenv("NOMINATIM_BASE_URL", "http://nominatim.internal:8080/")
        assert geo._nominatim_base_url() == "http://nominatim.internal:8080"
        assert geo._should_pace_nominatim() is False
        monkeypatch.delenv("NOMINATIM_BASE_URL", raising=False)
        monkeypatch.setenv("GEO_DISABLE_NOMINATIM_PACE", "1")
        assert geo._should_pace_nominatim() is False
        monkeypatch.setenv("OSRM_BASE_URL", "http://osrm.internal:5000/")
        monkeypatch.setenv("PHOTON_BASE_URL", "http://photon.internal:2322/")
        assert geo._osrm_base_url() == "http://osrm.internal:5000"
        assert geo._photon_base_url() == "http://photon.internal:2322"

        calls = 0

        async def _slow_route(from_coords, to_coords):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.05)
            return {
                "distance_km": 4.2,
                "eta_minutes": 11,
                "geometry": [[from_coords[0], from_coords[1]], [to_coords[0], to_coords[1]]],
                "source": "osrm",
            }

        with monkeypatch.context() as m:
            m.setattr(geo, "_fetch_osrm_route", _slow_route)

            async def _run_concurrent():
                return await asyncio.gather(
                    *[geo.get_route_preview((42.82, 74.61), (42.87, 74.60)) for _ in range(5)]
                )

            results = asyncio.run(_run_concurrent())
            assert calls == 1
            assert all(r["source"] == "osrm" and r["distance_km"] == 4.2 for r in results)

        # Verify 429 triggers per-provider backoff on the real _fetch_osrm_route.
        http_hits = 0

        class _RateResp:
            status_code = 429
            headers = {"Retry-After": "45"}

            def raise_for_status(self):
                raise AssertionError("429 should be handled before raise_for_status")

        class _FakeGeoClient:
            async def get(self, url, params=None):
                nonlocal http_hits
                http_hits += 1
                return _RateResp()

        monkeypatch.setattr(geo, "_in_pytest_without_override", lambda: False)
        monkeypatch.setattr(geo, "_get_geo_http_client", lambda: _FakeGeoClient())
        assert asyncio.run(geo._fetch_osrm_route((42.82, 74.61), (42.87, 74.60))) is None
        assert geo._provider_in_backoff("osrm") is True
        assert asyncio.run(geo._fetch_osrm_route((42.82, 74.61), (42.87, 74.60))) is None
        assert http_hits == 1
    finally:
        geo.reset_geo_cache()


def test_sprint12_async_routes_close_db_before_await(client, db, monkeypatch):
    import asyncio
    import schemas
    from routers import trip_requests as tr_router

    driver = _user(db, "+996555740001", "Водитель S12R")
    pax = _user(db, "+996555740002", "Пассажир S12R")
    today = get_bishkek_today_str()
    d_trip = models.Trip(
        user_id=driver.id,
        role="driver",
        origin="Асанбай",
        destination="ЦУМ",
        origin_lat=42.8240,
        origin_lng=74.6305,
        dest_lat=42.8757,
        dest_lng=74.6131,
        time="09:00",
        date=today,
        seats=3,
        status="active",
    )
    p_trip = models.Trip(
        user_id=pax.id,
        role="passenger",
        origin="Асанбай",
        destination="ЦУМ",
        origin_lat=42.8260,
        origin_lng=74.6295,
        dest_lat=42.8750,
        dest_lng=74.6120,
        time="09:00",
        date=today,
        seats=1,
        status="active",
    )
    db.add_all([d_trip, p_trip])
    db.commit()
    db.refresh(d_trip)
    db.refresh(p_trip)
    db.refresh(pax)

    events: list[str] = []
    orig_close = db.close

    def _spy_close():
        events.append("db.close")
        return orig_close()

    async def _spy_limit(*args, **kwargs):
        events.append("enforce_user_limit")

    monkeypatch.setattr(db, "close", _spy_close)
    monkeypatch.setattr(tr_router, "enforce_user_limit", _spy_limit)

    res = asyncio.run(
        tr_router.send_trip_request(
            schemas.TripRequestCreate(trip_id=d_trip.id, requester_trip_id=p_trip.id),
            current_user=pax,
            db=db,
        )
    )
    assert res["status"] == "pending"
    assert events[:2] == ["db.close", "enforce_user_limit"]

    # Passenger pickup-plan must use snapshotted user_id rather than detached current_user.
    db.expire_all()
    req_row = db.query(models.TripRequest).filter_by(trip_id=d_trip.id, requester_id=pax.id).first()
    req_row.status = "accepted"
    db.commit()
    plan_resp = client.get(f"/trips/{d_trip.id}/pickup-plan", headers=_headers(pax))
    assert plan_resp.status_code == 200, plan_resp.text


def test_audit058_retention_commits_photo_clear_without_other_work(client, db, monkeypatch):
    import trip_maintenance

    monkeypatch.setenv("RETENTION_ENABLED", "true")
    deleted = models.User(
        name="Удалённый пользователь",
        phone="deleted_905_abc",
        photo="https://i.ibb.co/demo/deleted.jpg",
        car_photo="https://i.ibb.co/demo/deleted-car.jpg",
    )
    db.add(deleted)
    db.commit()
    deleted_id = deleted.id

    # Production runs retention in its own short-lived session; closing it must
    # not roll back the photo cleanup when the other retention batches are empty.
    with database.SessionLocal() as worker_db:
        stats = trip_maintenance.apply_data_retention(worker_db)
    assert stats["cleared_account_photos"] == 1

    with database.SessionLocal() as check_db:
        saved = check_db.get(models.User, deleted_id)
        assert saved.photo is None
        assert saved.car_photo is None


def test_audit059_geo_singleflight_survives_creator_cancellation():
    import asyncio
    import geo

    async def _run():
        calls = 0
        started = asyncio.Event()
        release = asyncio.Event()

        async def _factory():
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return "ok"

        loop = asyncio.get_running_loop()
        inflight = geo._inflight_geo.setdefault(loop, {})

        first = asyncio.create_task(geo._singleflight("audit059", _factory))
        await started.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        # The shielded task still runs, so the key must stay for new callers.
        assert "audit059" in inflight

        second = asyncio.create_task(geo._singleflight("audit059", _factory))
        await asyncio.sleep(0)
        release.set()
        assert await second == "ok"
        assert calls == 1
        await asyncio.sleep(0)
        assert "audit059" not in inflight

        # A failing task is shared with the next caller and then cleaned up.
        fail_started = asyncio.Event()
        fail_release = asyncio.Event()

        async def _failing():
            nonlocal calls
            calls += 1
            fail_started.set()
            await fail_release.wait()
            raise RuntimeError("geo down")

        aborted = asyncio.create_task(geo._singleflight("audit059-fail", _failing))
        await fail_started.wait()
        aborted.cancel()
        with pytest.raises(asyncio.CancelledError):
            await aborted
        assert "audit059-fail" in inflight

        waiter = asyncio.create_task(geo._singleflight("audit059-fail", _failing))
        await asyncio.sleep(0)
        fail_release.set()
        with pytest.raises(RuntimeError, match="geo down"):
            await waiter
        await asyncio.sleep(0)
        assert "audit059-fail" not in inflight
        assert calls == 2

    asyncio.run(_run())


def test_audit060_blocked_user_contact_share_does_not_verify(client, db, monkeypatch):
    from routers import bot as bot_router

    blocked = _user(db, "+996555750001", "Заблокированный")
    blocked.is_blocked = True
    blocked.is_verified = False
    db.commit()
    blocked_id = blocked.id

    sent: list[str] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append(text)
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)

    response = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000201},
                "from": {"id": 900000201, "first_name": "Заблокированный"},
                "contact": {"user_id": 900000201, "phone_number": "996555750001"},
            }
        },
    )
    assert response.status_code == 200
    db.expire_all()
    assert db.get(models.User, blocked_id).is_verified is False
    assert sent
    assert "верифицирован" not in sent[-1].lower()
    assert "ограничен" in sent[-1]

    # /status must not claim an active verified account.
    sent.clear()
    status = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000201},
                "from": {"id": 900000201, "first_name": "Заблокированный"},
                "text": "/status",
            }
        },
    )
    assert status.status_code == 200
    assert sent == [bot_router._BLOCKED_ACCOUNT_REPLY]


def test_audit060_blocked_user_challenge_and_verified_status(client, db, monkeypatch):
    from routers import bot as bot_router

    blocked = _user(db, "+996555750002", "Заблокированный чат")
    blocked.is_blocked = True
    blocked.is_verified = False
    db.add(
        models.TelegramBinding(
            phone="+996 555 750 002",
            phone_normalized="996555750002",
            chat_id=900000202,
        )
    )
    db.commit()

    sent: list[str] = []
    answers: list[str | None] = []

    async def fake_send(chat_id, text, reply_markup=None):
        sent.append(text)
        return True

    async def fake_answer(callback_id, text=None):
        answers.append(text)
        return True

    monkeypatch.setattr(auth, "send_telegram_message", fake_send)
    monkeypatch.setattr(auth, "answer_telegram_callback", fake_answer)

    created = client.post("/auth/telegram-challenge")
    assert created.status_code == 200
    challenge_id = created.json()["challenge_id"]
    verifier = created.json()["verifier"]

    # /start auth_ must not offer login confirmation to a blocked account.
    started = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000202},
                "from": {"id": 900000202, "first_name": "Заблокированный чат"},
                "text": f"/start auth_{challenge_id}",
            }
        },
    )
    assert started.status_code == 200
    assert sent == [bot_router._BLOCKED_ACCOUNT_REPLY]
    status = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert status.json()["status"] == "pending"

    # Confirm callback must not verify the challenge or claim success.
    sent.clear()
    callback = client.post(
        "/bot/webhook",
        json={
            "callback_query": {
                "id": "cb-1",
                "from": {"id": 900000202},
                "message": {"chat": {"id": 900000202, "type": "private"}},
                "data": f"auth_ok:{challenge_id}",
            }
        },
    )
    assert callback.status_code == 200
    assert answers == ["Доступ ограничен"]
    assert sent == [bot_router._BLOCKED_ACCOUNT_REPLY]
    status = client.post(
        "/auth/telegram-challenge/status",
        json={"challenge_id": challenge_id, "verifier": verifier},
    )
    assert status.json()["status"] == "pending"

    # A non-blocked user still gets the true verification flag in /status.
    unverified = _user(db, "+996555750003", "Без верификации")
    unverified.is_verified = False
    db.add(
        models.TelegramBinding(
            phone="+996 555 750 003",
            phone_normalized="996555750003",
            chat_id=900000203,
        )
    )
    db.commit()
    sent.clear()
    ok_status = client.post(
        "/bot/webhook",
        json={
            "message": {
                "chat": {"id": 900000203},
                "from": {"id": 900000203, "first_name": "Без верификации"},
                "text": "/status",
            }
        },
    )
    assert ok_status.status_code == 200
    assert "Не подтверждена" in sent[-1]
    assert "Подтверждена ✅" not in sent[-1]


def test_moderate_abuse_report_uses_table_scoped_for_update_with_nullable_reporter(client, db, monkeypatch):
    import dependencies
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.orm import joinedload

    admin_user = _user(db, "+996555880001", "Админ")
    target = _user(db, "+996555880002", "Нарушитель")
    report = models.AbuseReport(
        reporter_id=None,
        target_user_id=target.id,
        reason="spam",
        details="Nullable reporter test",
        status="open",
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    monkeypatch.setattr(dependencies, "_ADMIN_PHONES", {"996555880001"})

    # Verify PostgreSQL compilation scopes FOR UPDATE strictly to abuse_reports
    pg_sql = str(
        db.query(models.AbuseReport)
        .options(
            joinedload(models.AbuseReport.reporter).defer(models.User.payment_details),
            joinedload(models.AbuseReport.target_user).defer(models.User.payment_details),
        )
        .filter(models.AbuseReport.id == report.id)
        .with_for_update(of=models.AbuseReport)
        .statement.compile(dialect=postgresql.dialect())
    ).lower()
    assert "for update of abuse_reports" in pg_sql
    assert "payment_details" not in pg_sql

    resp = client.patch(
        f"/admin/reports/{report.id}",
        headers=_headers(admin_user),
        json={"status": "resolved", "block_target": True},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "resolved"
    assert resp.json()["target_is_blocked"] is True


def test_create_review_without_trip_id_picks_newest_completed_trip(client, db):
    driver = _user(db, "+996555880011", "Водитель Повторов")
    passenger = _user(db, "+996555880012", "Пассажир Повторов")
    today = get_bishkek_today_str()

    trip_old = models.Trip(
        user_id=driver.id, role="driver", origin="А", destination="Б",
        time="09:00", date=today, seats=3, seats_taken=1, status="completed",
    )
    trip_new = models.Trip(
        user_id=driver.id, role="driver", origin="В", destination="Г",
        time="15:00", date=today, seats=3, seats_taken=1, status="completed",
    )
    db.add_all([trip_old, trip_new])
    db.commit()
    db.refresh(trip_old)
    db.refresh(trip_new)

    db.add_all([
        models.TripRequest(trip_id=trip_old.id, requester_id=passenger.id, driver_id=driver.id, status="completed"),
        models.TripRequest(trip_id=trip_new.id, requester_id=passenger.id, driver_id=driver.id, status="completed"),
    ])
    db.commit()

    # Old trip already reviewed.
    db.add(models.Review(
        user_id=driver.id, author_id=passenger.id, author_name=passenger.name,
        trip_id=trip_old.id, rating=5, text="Старая поездка",
    ))
    db.commit()

    # Reviewing without trip_id must pick trip_new (ORDER BY id DESC), not hit 409 on trip_old.
    resp = client.post(
        "/reviews/",
        headers=_headers(passenger),
        json={"user_id": driver.id, "rating": 4, "text": "Новая поездка"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["trip_id"] == trip_new.id


def test_geo_places_preserves_private_cache_control_header(client, db):
    user = _user(db, "+996555880021", "Гео Пользователь")
    resp = client.get("/geo/places", headers=_headers(user))
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "private, max-age=3600"
    assert "pragma" not in {k.lower() for k in resp.headers.keys()}







