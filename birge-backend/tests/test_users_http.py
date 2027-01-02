from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import auth
import database
import main
import models


@pytest.fixture()
def client():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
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


def _user(db, phone: str = "+996555000010", name: str = "Пользователь", verified: bool = True):
    user = models.User(
        name=name,
        phone=phone,
        payment_bank="MBank",
        payment_details=phone,
        is_verified=verified,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _headers(user):
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': str(user.id)})}"}


def _future_date(days: int = 1) -> str:
    return (
        datetime.strptime(main.get_bishkek_today_str(), "%Y-%m-%d") + timedelta(days=days)
    ).strftime("%Y-%m-%d")


def _trip(
    db,
    user,
    *,
    role: str = "driver",
    date: str = None,
    time: str = "08:15",
    status: str = "active",
    seats: int | None = None,
    seats_taken: int = 0,
):
    resolved_seats = seats if seats is not None else (1 if role == "passenger" else 3)
    trip = models.Trip(
        user_id=user.id,
        role=role,
        origin="Ала-Арча",
        destination="ЦУМ",
        time=time,
        date=date,
        status=status,
        seats=resolved_seats,
        seats_taken=seats_taken,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip


def _accepted_request(db, trip, passenger, requester_trip_id=None):
    request = models.TripRequest(
        trip_id=trip.id,
        requester_id=passenger.id,
        requester_trip_id=requester_trip_id,
        driver_id=trip.user_id,
        status="accepted",
    )
    db.add(request)
    db.commit()
    db.refresh(request)
    return request


def test_users_me_patch_and_public_profile(client, db):
    user = _user(db, name="Старое имя")
    headers = _headers(user)

    updated = client.patch(
        "/users/me",
        headers=headers,
        json={"name": "Новое имя", "car_model": "Toyota", "car_plate": "A123BC"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Новое имя"
    assert updated.json()["car_model"] == "Toyota"

    public = client.get(f"/users/{user.id}", headers=headers)
    assert public.status_code == 200
    body = public.json()
    assert body["id"] == user.id
    assert body["name"] == "Новое имя"
    assert "phone" not in body
    assert "payment_bank" not in body
    assert "payment_details" not in body

    assert client.get("/users/999999", headers=headers).status_code == 404
    assert client.get("/users/me").status_code == 401


def test_public_profile_is_limited_to_self_and_accepted_trip(client, db):
    driver = _user(db, phone="+996555000017", name="Водитель")
    driver.car_plate = "A123BC"
    passenger = _user(db, phone="+996555000018", name="Пассажир")
    co_passenger = _user(db, phone="+996555000019", name="Попутчик")
    stranger = _user(db, phone="+996555000020", name="Посторонний")
    db.commit()

    trip = _trip(db, driver, seats=3, seats_taken=2)
    _accepted_request(db, trip, passenger)
    _accepted_request(db, trip, co_passenger)
    db.add(
        models.TripRequest(
            trip_id=trip.id,
            requester_id=stranger.id,
            driver_id=driver.id,
            status="pending",
        )
    )
    db.commit()

    own = client.get(f"/users/{driver.id}", headers=_headers(driver))
    assert own.status_code == 200
    assert own.json()["car_plate"] == "A123BC"

    shared_driver = client.get(f"/users/{driver.id}", headers=_headers(passenger))
    assert shared_driver.status_code == 200
    assert shared_driver.json()["car_plate"] == "A123BC"

    shared_passenger = client.get(f"/users/{passenger.id}", headers=_headers(driver))
    assert shared_passenger.status_code == 200

    shared_co_passenger = client.get(
        f"/users/{co_passenger.id}", headers=_headers(passenger)
    )
    assert shared_co_passenger.status_code == 200

    for target in (driver, passenger, co_passenger):
        blocked = client.get(f"/users/{target.id}", headers=_headers(stranger))
        assert blocked.status_code == 404
        assert blocked.json() == {"detail": "User not found"}
        assert "A123BC" not in blocked.text


def test_public_profile_is_rate_limited(client, db, monkeypatch):
    user = _user(db, phone="+996555000021")
    calls = []

    def deny(*args, **kwargs):
        calls.append(args)
        raise HTTPException(status_code=429, detail="Too many requests")

    monkeypatch.setattr("routers.users.enforce_user_limit_sync", deny)
    response = client.get(f"/users/{user.id}", headers=_headers(user))
    assert response.status_code == 429
    assert calls == [(user.id, "user.profile.read", 60, 60)]


def test_users_trips_and_active_trip(client, db):
    driver = _user(db, phone="+996555000011", name="Водитель")
    passenger = _user(db, phone="+996555000012", name="Пассажир")
    trip = _trip(
        db,
        driver,
        date=main.get_bishkek_today_str(),
        status="matched",
        seats=2,
        seats_taken=1,
    )
    _accepted_request(db, trip, passenger)

    driver_history = client.get("/users/me/trips", headers=_headers(driver))
    assert driver_history.status_code == 200
    assert any(item["id"] == trip.id for item in driver_history.json())

    passenger_history = client.get("/users/me/trips", headers=_headers(passenger))
    assert passenger_history.status_code == 200
    assert any(item["id"] == trip.id for item in passenger_history.json())

    passenger_active = client.get("/users/me/active-trip", headers=_headers(passenger))
    assert passenger_active.status_code == 200
    assert passenger_active.json()["found"] is True
    assert passenger_active.json()["trip_id"] == trip.id
    assert passenger_active.json()["role"] == "passenger"

    driver_active = client.get("/users/me/active-trip", headers=_headers(driver))
    assert driver_active.status_code == 200
    assert driver_active.json()["found"] is True
    assert driver_active.json()["trip_id"] == trip.id
    assert driver_active.json()["role"] == "driver"


def test_users_trips_sorted_by_date_time_desc(client, db):
    driver = _user(db, phone="+996555000099", name="Водитель Сортировки")
    # Intentionally create later time with LOWER id and older date with HIGHEST id
    t_afternoon = _trip(db, driver, date="2026-12-12", time="13:25", status="completed")
    t_morning = _trip(db, driver, date="2026-12-12", time="08:15", status="completed")
    t_older = _trip(db, driver, date="2026-11-28", time="22:00", status="completed")

    resp = client.get("/users/me/trips", headers=_headers(driver))
    assert resp.status_code == 200
    ordered_ids = [item["id"] for item in resp.json()]
    assert ordered_ids == [t_afternoon.id, t_morning.id, t_older.id]


def test_users_verify_telegram_flow(client, db):
    user = _user(db, phone="+996555000013", verified=False)
    headers = _headers(user)

    first = client.post("/users/me/verify", headers=headers)
    assert first.status_code == 200
    assert first.json()["status"] == "need_telegram"
    assert first.json()["bot_url"] == f"https://t.me/{auth.TELEGRAM_BOT_USERNAME}"
    assert "996555000013" not in first.json()["bot_url"]

    digits = "".join(ch for ch in user.phone if ch.isdigit())
    db.add(
        models.TelegramBinding(
            phone=user.phone,
            phone_normalized=digits,
            chat_id=123456789,
        )
    )
    db.commit()

    second = client.post("/users/me/verify", headers=headers)
    assert second.status_code == 200
    assert second.json()["status"] == "verified"

    db.refresh(user)
    assert user.is_verified is True


def test_users_verify_runs_db_work_off_event_loop(client, db, monkeypatch):
    import threading

    user = _user(db, phone="+996555000096", verified=False)
    digits = "".join(ch for ch in user.phone if ch.isdigit())
    db.add(
        models.TelegramBinding(
            phone=user.phone,
            phone_normalized=digits,
            chat_id=123456796,
        )
    )
    db.commit()
    seen = {}
    original_get_chat = auth.get_telegram_chat_id

    def get_telegram_chat_id(phone, db_session):
        seen["thread"] = threading.current_thread()
        return original_get_chat(phone, db_session)

    async def fake_send(chat_id, text, reply_markup=None):
        return True

    monkeypatch.setattr(auth, "get_telegram_chat_id", get_telegram_chat_id)
    monkeypatch.setattr(auth, "send_telegram_message", fake_send)

    response = client.post("/users/me/verify", headers=_headers(user))

    assert response.status_code == 200
    assert response.json()["status"] == "verified"
    assert seen["thread"] is not threading.main_thread()


def test_users_scheduled_trips_for_driver_and_passenger(client, db):
    driver = _user(db, phone="+996555000014", name="Водитель")
    passenger = _user(db, phone="+996555000015", name="Пассажир")
    future = _future_date()

    driver_trip = _trip(
        db,
        driver,
        date=future,
        status="scheduled",
        seats=3,
        seats_taken=1,
    )
    passenger_trip = _trip(
        db,
        passenger,
        role="passenger",
        date=future,
        status="scheduled",
    )
    _accepted_request(
        db,
        driver_trip,
        passenger,
        requester_trip_id=passenger_trip.id,
    )

    driver_data = client.get("/users/me/scheduled-trips", headers=_headers(driver))
    assert driver_data.status_code == 200
    driver_entry = next(item for item in driver_data.json() if item["trip_id"] == driver_trip.id)
    assert driver_entry["role"] == "driver"
    assert driver_entry["passengers"][0]["id"] == passenger.id

    passenger_data = client.get("/users/me/scheduled-trips", headers=_headers(passenger))
    assert passenger_data.status_code == 200
    passenger_entry = next(
        item for item in passenger_data.json() if item["trip_id"] == driver_trip.id
    )
    assert passenger_entry["role"] == "passenger"
    assert passenger_entry["driver"]["id"] == driver.id


def test_users_scheduled_trips_include_completed_trips_for_reviews(client, db):
    driver = _user(db, phone="+996555000021", name="Водитель Завершённый")
    p1 = _user(db, phone="+996555000022", name="Пассажир 1")
    p2 = _user(db, phone="+996555000023", name="Пассажир 2")
    today = main.get_bishkek_today_str()

    planned = _trip(db, driver, date=_future_date(), status="scheduled", seats=3, seats_taken=1)
    planned_pax_trip = _trip(db, p1, role="passenger", date=_future_date(), status="scheduled")
    _accepted_request(db, planned, p1, requester_trip_id=planned_pax_trip.id)

    done = _trip(db, driver, date=today, status="completed", seats=3, seats_taken=2)
    p1_trip = _trip(db, p1, role="passenger", date=today, status="completed")
    p2_trip = _trip(db, p2, role="passenger", date=today, status="completed")
    for pax, pax_trip in ((p1, p1_trip), (p2, p2_trip)):
        req = _accepted_request(db, done, pax, requester_trip_id=pax_trip.id)
        req.status = "completed"
    db.commit()

    cancelled = _trip(db, driver, date=today, status="cancelled", seats=3)
    cancelled_pax_trip = _trip(db, p2, role="passenger", date=today, status="cancelled")
    cancelled_req = _accepted_request(db, cancelled, p2, requester_trip_id=cancelled_pax_trip.id)
    cancelled_req.status = "cancelled"
    db.commit()

    def fetch(user):
        response = client.get("/users/me/scheduled-trips", headers=_headers(user))
        assert response.status_code == 200, response.text
        return response.json()

    driver_rows = fetch(driver)
    planned_row = next(row for row in driver_rows if row["trip_id"] == planned.id)
    assert planned_row["status"] == "scheduled"
    assert planned_row["passengers"][0]["id"] == p1.id

    done_row = next(row for row in driver_rows if row["trip_id"] == done.id)
    assert done_row["status"] == "completed"
    assert {p["id"] for p in done_row["passengers"]} == {p1.id, p2.id}
    assert all(p["reviewed"] is False for p in done_row["passengers"])
    assert all(row["trip_id"] != cancelled.id for row in driver_rows)

    # Driver rates one passenger; only that passenger becomes reviewed.
    r_review = client.post(
        "/reviews/",
        headers=_headers(driver),
        json={"user_id": p1.id, "rating": 5, "text": "Отлично", "trip_id": done.id},
    )
    assert r_review.status_code == 200, r_review.text

    done_row = next(row for row in fetch(driver) if row["trip_id"] == done.id)
    by_id = {p["id"]: p for p in done_row["passengers"]}
    assert by_id[p1.id]["reviewed"] is True
    assert by_id[p2.id]["reviewed"] is False

    # Passenger sees the completed trip with the driver and can rate them.
    p1_done = next(row for row in fetch(p1) if row["trip_id"] == done.id)
    assert p1_done["status"] == "completed"
    assert p1_done["driver"]["id"] == driver.id
    assert p1_done["driver"]["reviewed"] is False

    r_pax_review = client.post(
        "/reviews/",
        headers=_headers(p1),
        json={"user_id": driver.id, "rating": 5, "text": "Спасибо", "trip_id": done.id},
    )
    assert r_pax_review.status_code == 200, r_pax_review.text

    p1_done = next(row for row in fetch(p1) if row["trip_id"] == done.id)
    assert p1_done["driver"]["reviewed"] is True


def test_users_photo_validates_file_before_external_upload(client, db, monkeypatch):
    monkeypatch.setenv("IMGBB_API_KEY", "test-key")
    user = _user(db, phone="+996555000016")
    headers = _headers(user)

    empty = client.post(
        "/users/me/photo",
        headers=headers,
        files={"file": ("avatar.png", b"", "image/png")},
    )
    assert empty.status_code == 400

    invalid = client.post(
        "/users/me/photo",
        headers=headers,
        files={"file": ("avatar.png", b"not-an-image", "image/png")},
    )
    assert invalid.status_code == 400


def test_users_me_export_and_audit_log(client, db):
    driver = _user(db, phone="+996555000031", name="Экспорт Водитель")
    passenger = _user(db, phone="+996555000032", name="Экспорт Пассажир")
    digits = "".join(ch for ch in driver.phone if ch.isdigit())
    db.add(models.TelegramBinding(phone=driver.phone, phone_normalized=digits, chat_id=987654321))
    trip = _trip(db, driver, date=_future_date(), status="scheduled", seats=3, seats_taken=1)
    _accepted_request(db, trip, passenger)
    db.add(models.Review(user_id=driver.id, author_id=passenger.id, author_name=passenger.name, trip_id=trip.id, text="Отлично", rating=5))
    db.add(models.ChatMessage(trip_id=trip.id, sender_id=driver.id, text="Выезжаю", timestamp="08:00"))
    db.commit()

    resp = client.get("/users/me/export", headers=_headers(driver))
    assert resp.status_code == 200
    body = resp.json()
    assert body["telegram_linked"] is True
    assert body["profile"]["phone"] == "+996555000031"
    assert body["profile"]["payment_bank"] == "MBank"
    assert body["profile"]["payment_details"] == driver.phone
    assert len(body["trips"]) == 1
    assert len(body["trip_requests"]) == 1
    assert len(body["reviews_received"]) == 1
    assert len(body["chat_messages"]) == 1
    assert body["chat_messages"][0]["text"] == "Выезжаю"

    audit = (
        db.query(models.AuditLog)
        .filter(models.AuditLog.actor_id == driver.id, models.AuditLog.action == "user.data_exported")
        .first()
    )
    assert audit is not None


def test_users_me_delete_blocks_in_progress_trip(client, db):
    driver = _user(db, phone="+996555000033", name="Активный Водитель")
    passenger = _user(db, phone="+996555000034", name="Активный Пассажир")
    trip = _trip(db, driver, status="in_progress", seats=3, seats_taken=1)
    _accepted_request(db, trip, passenger)

    driver_res = client.delete("/users/me", headers=_headers(driver))
    assert driver_res.status_code == 409

    passenger_res = client.delete("/users/me", headers=_headers(passenger))
    assert passenger_res.status_code == 409


def test_users_me_delete_scrubs_pii_releases_seats_and_revokes_sessions(client, db):
    driver = _user(db, phone="+996555000035", name="Водитель")
    victim = _user(db, phone="+996555000036", name="Удаляемый")
    victim.car_model = "Honda Fit"
    victim.car_plate = "01KG999XYZ"
    future = _future_date()
    digits = "".join(ch for ch in victim.phone if ch.isdigit())
    db.add(models.TelegramBinding(phone=victim.phone, phone_normalized=digits, chat_id=555666777))
    db.add(models.RefreshSession(
        user_id=victim.id,
        jti_hash="a" * 64,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        family_id="fam1",
    ))

    # Driver trip that was full because victim accepted a seat.
    driver_trip = _trip(db, driver, date=future, status="matched", seats=1, seats_taken=1)
    victim_passenger_trip = _trip(db, victim, role="passenger", date=future, status="matched")
    _accepted_request(db, driver_trip, victim, requester_trip_id=victim_passenger_trip.id)

    # Also victim's own future driver trip.
    victim_driver_trip = _trip(db, victim, role="driver", date=future, status="scheduled")
    db.commit()

    victim_headers = _headers(victim)
    res = client.delete("/users/me", headers=victim_headers)
    assert res.status_code == 200
    payload = res.json()
    assert payload["deleted"] is True
    assert payload["cancelled_trips"] == 2
    assert payload["released_bookings"] == 1

    # Old JWT must immediately stop working.
    assert client.get("/users/me", headers=victim_headers).status_code == 401

    db.expire_all()
    refreshed_victim = db.query(models.User).filter(models.User.id == victim.id).first()
    assert refreshed_victim.phone.startswith(f"deleted_{victim.id}_")
    assert "+996555000036" != refreshed_victim.phone
    assert refreshed_victim.car_model is None
    assert refreshed_victim.payment_bank is None
    assert refreshed_victim.payment_details is None
    assert refreshed_victim.is_verified is False

    refreshed_driver_trip = db.query(models.Trip).filter(models.Trip.id == driver_trip.id).first()
    assert refreshed_driver_trip.seats_taken == 0
    assert refreshed_driver_trip.status == "scheduled"

    refreshed_own = db.query(models.Trip).filter(models.Trip.id == victim_driver_trip.id).first()
    assert refreshed_own.status == "cancelled"

    assert db.query(models.TelegramBinding).filter(models.TelegramBinding.phone_normalized == digits).first() is None
    assert db.query(models.RefreshSession).filter(models.RefreshSession.user_id == victim.id).first() is None

    audit = (
        db.query(models.AuditLog)
        .filter(models.AuditLog.actor_id == victim.id, models.AuditLog.action == "user.account_deleted")
        .first()
    )
    assert audit is not None
    assert "+996555000036" not in (audit.details or "")


def test_users_me_delete_removes_legacy_telegram_bindings(client, db):
    victim_phone = "+996555991001"
    other_phone = "+996555991002"
    victim = _user(db, phone=victim_phone, name="Legacy owner")
    _user(db, phone=other_phone, name="Other owner")
    db.add_all([
        models.TelegramBinding(
            phone="0555991001",
            phone_normalized=None,
            chat_id=991001001,
        ),
        models.TelegramBinding(
            phone="+996 555 991 001",
            phone_normalized="0555991001",
            chat_id=991001002,
        ),
        models.TelegramBinding(
            phone="8 0555 991 001",
            phone_normalized=None,
            chat_id=991001003,
        ),
        models.TelegramBinding(
            phone=other_phone,
            phone_normalized="996555991002",
            chat_id=991002001,
        ),
    ])
    db.commit()
    victim_chat_ids = {991001001, 991001002, 991001003}
    assert auth.get_telegram_chat_id(victim_phone, db) in victim_chat_ids
    assert {
        row.chat_id for row in auth.find_telegram_bindings_by_phone(victim_phone, db)
    } == victim_chat_ids

    res = client.delete("/users/me", headers=_headers(victim))
    assert res.status_code == 200, res.text

    db.expire_all()
    assert db.query(models.TelegramBinding).filter(
        models.TelegramBinding.chat_id.in_(victim_chat_ids)
    ).count() == 0
    assert db.query(models.TelegramBinding).filter_by(chat_id=991002001).count() == 1

    _user(db, phone=victim_phone, name="New owner")
    assert auth.get_telegram_chat_id(victim_phone, db) is None
