"""HTTP tests for public showcase profiles, car photo upload, bio/socials, and trip inquiries."""
from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

os.environ["DATABASE_URL"] = "sqlite:///./_test_birge.db"
os.environ["RENDER_EXTERNAL_URL"] = ""
os.environ["ENVIRONMENT"] = "test"
os.environ["ADMIN_PHONES"] = "+996555000001"

from fastapi.testclient import TestClient
from sqlalchemy import event

import auth
import database
import main
import models
import rate_limit
from rate_limit import get_rate_limiter


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_users():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    get_rate_limiter().reset_memory()
    db = database.SessionLocal()
    try:
        driver = models.User(
            name="Бакыт",
            phone="+996555440001",
            car_model="Toyota Camry",
            car_color="Белый",
            car_plate="01KG777ZZZ",
            payment_bank="MBank",
            payment_details="+996555440001",
            is_verified=True,
        )
        pax_a = models.User(name="Айгерим", phone="+996555440002")
        pax_b = models.User(name="Эрлан", phone="+996555440003")
        db.add_all([driver, pax_a, pax_b])
        db.commit()
        for user in (driver, pax_a, pax_b):
            db.refresh(user)

        review = models.Review(
            user_id=driver.id,
            author_id=pax_b.id,
            author_name="Эрлан",
            text="Очень аккуратный водитель",
            rating=5,
        )
        trip = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=main.get_bishkek_today_str(),
            seats=3,
            seats_taken=0,
            price_per_seat=120,
            status="active",
        )
        db.add_all([review, trip])
        db.commit()
        db.refresh(driver)
        db.refresh(pax_a)
        db.refresh(pax_b)
        db.refresh(trip)

        tokens = {
            "driver": auth.create_access_token({"sub": str(driver.id), "ver": driver.token_version or 0}),
            "pax_a": auth.create_access_token({"sub": str(pax_a.id), "ver": pax_a.token_version or 0}),
            "pax_b": auth.create_access_token({"sub": str(pax_b.id), "ver": pax_b.token_version or 0}),
        }
        ids = {
            "driver": driver.id,
            "pax_a": pax_a.id,
            "pax_b": pax_b.id,
            "trip": trip.id,
        }
        return ids, tokens
    finally:
        db.close()


def _add_trip(
    user_id: int,
    *,
    role: str = "passenger",
    origin: str = "мкр. Асанбай",
    destination: str = "ЦУМ (Центр)",
    time: str = "08:30",
    date: str | None = None,
    seats: int = 1,
    status: str = "active",
) -> int:
    db = database.SessionLocal()
    try:
        trip = models.Trip(
            user_id=user_id,
            role=role,
            origin=origin,
            destination=destination,
            time=time,
            date=date or main.get_bishkek_today_str(),
            seats=seats,
            status=status,
        )
        db.add(trip)
        db.commit()
        db.refresh(trip)
        return trip.id
    finally:
        db.close()


def test_profile_bio_socials_car_photo_and_public_privacy(monkeypatch):
    ids, tokens = _seed_users()
    client = TestClient(main.app)

    # Update bio and social handles (leading @ stripped).
    r_patch = client.patch(
        "/users/me",
        headers=_headers(tokens["driver"]),
        json={
            "bio": "Езжу спокойно, без курения",
            "whatsapp_phone": "+996 555 440 001",
            "telegram_username": "@bakyt_kg",
            "instagram_handle": "@bakyt.drive",
            "show_socials_in_profile": False,
        },
    )
    assert r_patch.status_code == 200, r_patch.text
    updated = r_patch.json()
    assert updated["bio"] == "Езжу спокойно, без курения"
    assert updated["telegram_username"] == "bakyt_kg"
    assert updated["instagram_handle"] == "bakyt.drive"

    # Mock ImgBB and upload car photo.
    class _FakeResp:
        status_code = 200

        def json(self):
            return {"data": {"url": "https://i.ibb.co/demo/camry.jpg"}}

    captured_upload: dict[str, object] = {}

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, params=None, data=None, **kwargs):
            captured_upload["url"] = url
            captured_upload["params"] = params
            captured_upload["data"] = data
            return _FakeResp()

    monkeypatch.setenv("IMGBB_API_KEY", "test-imgbb-key")
    monkeypatch.setattr("routers.users.httpx.AsyncClient", _FakeClient)

    import struct
    import zlib

    def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    minimal_png = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00")
        + _png_chunk(b"IEND", b"")
    )

    r_car = client.post(
        "/users/me/car-photo",
        headers=_headers(tokens["driver"]),
        files={"file": ("car.png", minimal_png, "image/png")},
    )
    assert r_car.status_code == 200, r_car.text
    assert r_car.json()["car_photo"] == "https://i.ibb.co/demo/camry.jpg"
    assert captured_upload["params"] is None
    assert captured_upload["data"]["key"] == "test-imgbb-key"

    # Legacy /users/{id} still hides strangers.
    assert client.get(f"/users/{ids['driver']}", headers=_headers(tokens["pax_a"])).status_code == 404

    # Public showcase exposes car photo, bio, reviews, but hides car_plate and private socials.
    r_pub = client.get(f"/users/{ids['driver']}/public", headers=_headers(tokens["pax_a"]))
    assert r_pub.status_code == 200, r_pub.text
    pub = r_pub.json()
    assert pub["car_photo"] == "https://i.ibb.co/demo/camry.jpg"
    assert pub["bio"] == "Езжу спокойно, без курения"
    assert pub["car_plate"] is None
    assert "phone" not in pub
    assert "payment_bank" not in pub
    assert "payment_details" not in pub
    assert pub["whatsapp_phone"] is None
    assert pub["telegram_username"] is None
    assert pub["reviews_count"] == 1
    assert pub["recent_reviews"][0]["text"] == "Очень аккуратный водитель"

    # Opt-in reveals socials publicly, still keeping phone & car_plate hidden.
    assert client.patch(
        "/users/me",
        headers=_headers(tokens["driver"]),
        json={"show_socials_in_profile": True},
    ).status_code == 200
    r_pub_socials = client.get(f"/users/{ids['driver']}/public", headers=_headers(tokens["pax_a"]))
    assert r_pub_socials.status_code == 200
    pub2 = r_pub_socials.json()
    assert pub2["telegram_username"] == "bakyt_kg"
    assert pub2["instagram_handle"] == "bakyt.drive"
    assert pub2["whatsapp_phone"] == "+996 555 440 001"
    assert pub2["car_plate"] is None


def test_public_profile_showcase_loads_only_five_recent_reviews_with_full_count():
    ids, tokens = _seed_users()
    client = TestClient(main.app)

    db = database.SessionLocal()
    try:
        for idx in range(7):
            author = models.User(name=f"Гость {idx}", phone=f"+9965554401{idx:02d}")
            db.add(author)
            db.flush()
            db.add(
                models.Review(
                    user_id=ids["driver"],
                    author_id=author.id,
                    author_name=author.name,
                    trip_id=None,
                    text=f"Отзыв {idx}",
                    rating=5,
                )
            )
        db.commit()
    finally:
        db.close()

    loaded_review_ids: set[int] = set()

    def track_load(target, context):
        loaded_review_ids.add(target.id)

    event.listen(models.Review, "load", track_load)
    try:
        response = client.get(
            f"/users/{ids['driver']}/public",
            headers=_headers(tokens["pax_a"]),
        )
    finally:
        event.remove(models.Review, "load", track_load)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reviews_count"] == 8
    assert [review["text"] for review in body["recent_reviews"]] == [
        "Отзыв 6",
        "Отзыв 5",
        "Отзыв 4",
        "Отзыв 3",
        "Отзыв 2",
    ]
    assert len(loaded_review_ids) == 5


def test_polling_endpoints_are_rate_limited(monkeypatch):
    ids, tokens = _seed_users()
    client = TestClient(main.app)

    class _StubLimiter:
        def __init__(self):
            self.calls = []
            self.counts = {}

        def hit_sync(self, key, limit, window_seconds, *, fail_closed=False):
            self.calls.append((key, limit, window_seconds))
            self.counts[key] = self.counts.get(key, 0) + 1
            return self.counts[key] <= 1

    limiter = _StubLimiter()
    monkeypatch.setattr(rate_limit, "get_rate_limiter", lambda: limiter)
    endpoints = [
        ("trip_request.status", f"/trip-requests/status/{ids['trip']}"),
        ("trip.detail.read", f"/trips/{ids['trip']}"),
        ("trip.messages.read", f"/trips/{ids['trip']}/messages"),
        ("trip.passengers.read", f"/trips/{ids['trip']}/passengers"),
    ]

    for _, path in endpoints:
        first = client.get(path, headers=_headers(tokens["driver"]))
        assert first.status_code == 200, (path, first.text)
        second = client.get(path, headers=_headers(tokens["driver"]))
        assert second.status_code == 429, path

    expected = {
        (f"user:{ids['driver']}:{action}", 120, 60)
        for action, _ in endpoints
    }
    assert {call for call in limiter.calls} == expected


def test_pre_request_trip_inquiries_are_scoped_per_asker():
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    _add_trip(ids["pax_a"])

    # Passenger A asks a question before sending any request, using a matching listing.
    r_ask = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_a"]),
        json={"text": "Можно с небольшим чемоданом?"},
    )
    assert r_ask.status_code == 200, r_ask.text
    assert r_ask.json()["asker_id"] == ids["pax_a"]

    # Passenger B cannot see Passenger A's private inquiry thread.
    r_b = client.get(f"/trips/{ids['trip']}/inquiries", headers=_headers(tokens["pax_b"]))
    assert r_b.status_code == 200
    assert r_b.json()["is_owner"] is False
    assert r_b.json()["threads"] == []

    # Driver sees Passenger A's thread and replies to asker_id=pax_a.
    r_drv = client.get(f"/trips/{ids['trip']}/inquiries", headers=_headers(tokens["driver"]))
    assert r_drv.status_code == 200
    assert r_drv.json()["is_owner"] is True
    assert len(r_drv.json()["threads"]) == 1
    assert r_drv.json()["threads"][0]["asker_id"] == ids["pax_a"]

    r_reply = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Да, багажник свободен!", "asker_id": ids["pax_a"]},
    )
    assert r_reply.status_code == 200, r_reply.text

    # Passenger A sees both messages in their thread.
    r_a = client.get(f"/trips/{ids['trip']}/inquiries", headers=_headers(tokens["pax_a"]))
    assert r_a.status_code == 200
    msgs = r_a.json()["threads"][0]["messages"]
    assert [m["text"] for m in msgs] == [
        "Можно с небольшим чемоданом?",
        "Да, багажник свободен!",
    ]


def test_driver_can_start_inquiry_with_passenger_who_has_active_trip():
    ids, tokens = _seed_users()
    client = TestClient(main.app)

    db = database.SessionLocal()
    try:
        db.add(
            models.Trip(
                user_id=ids["pax_b"],
                role="passenger",
                origin="мкр. Асанбай",
                destination="ЦУМ (Центр)",
                time="08:30",
                date=main.get_bishkek_today_str(),
                seats=1,
                status="active",
            )
        )
        db.commit()
    finally:
        db.close()

    # No prior inquiry or trip request: an active passenger listing is enough for
    # the driver to start the conversation.
    r_start = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте! Во сколько вам удобно?", "asker_id": ids["pax_b"]},
    )
    assert r_start.status_code == 200, r_start.text
    assert r_start.json()["asker_id"] == ids["pax_b"]

    r_b = client.get(f"/trips/{ids['trip']}/inquiries", headers=_headers(tokens["pax_b"]))
    assert r_b.status_code == 200
    thread = r_b.json()["threads"][0]
    assert thread["asker_id"] == ids["pax_b"]
    assert thread["messages"][0]["text"] == "Здравствуйте! Во сколько вам удобно?"


def test_driver_cannot_start_inquiry_outside_his_matches():
    ids, tokens = _seed_users()
    client = TestClient(main.app)

    db = database.SessionLocal()
    try:
        db.add(
            models.Trip(
                user_id=ids["pax_b"],
                role="passenger",
                origin="Кара-Балта",
                destination="Ош",
                time="20:00",
                date=main.get_bishkek_today_str(),
                seats=1,
                status="active",
            )
        )
        db.commit()
    finally:
        db.close()

    r_start = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте!", "asker_id": ids["pax_b"]},
    )
    assert r_start.status_code == 403, r_start.text


def test_guest_first_inquiry_requires_matching_trip():
    ids, tokens = _seed_users()
    client = TestClient(main.app)

    # No passenger listing: the guest cannot cold-message the driver.
    r_no_listing = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_a"]),
        json={"text": "Здравствуйте!"},
    )
    assert r_no_listing.status_code == 403, r_no_listing.text

    # Off-route listing: still rejected.
    _add_trip(ids["pax_b"], origin="Кара-Балта", destination="Ош", time="20:00")
    r_off_route = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_b"]),
        json={"text": "Здравствуйте!"},
    )
    assert r_off_route.status_code == 403, r_off_route.text

    # Same route and date, but outside the 30-minute window: rejected.
    _add_trip(ids["pax_b"], time="09:30")
    r_late = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_b"]),
        json={"text": "Здравствуйте!"},
    )
    assert r_late.status_code == 403, r_late.text

    # Matching listing: the guest can start the dialog.
    _add_trip(ids["pax_a"])
    r_match = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_a"]),
        json={"text": "Здравствуйте!"},
    )
    assert r_match.status_code == 200, r_match.text

    # An existing pending request on this trip also allows the first message.
    db = database.SessionLocal()
    try:
        db.add(
            models.TripRequest(
                trip_id=ids["trip"],
                requester_id=ids["pax_b"],
                driver_id=ids["driver"],
                status="pending",
            )
        )
        db.commit()
    finally:
        db.close()
    r_request = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_b"]),
        json={"text": "Здравствуйте!"},
    )
    assert r_request.status_code == 200, r_request.text


def test_guest_driver_cannot_start_inquiry_with_booked_passenger():
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    pax_trip_id = _add_trip(ids["pax_a"], status="scheduled")

    db = database.SessionLocal()
    try:
        db.add(
            models.TripRequest(
                trip_id=ids["trip"],
                requester_trip_id=pax_trip_id,
                requester_id=ids["pax_a"],
                driver_id=ids["driver"],
                status="accepted",
            )
        )
        other_driver = models.User(name="Другой водитель", phone="+996555440012")
        db.add(other_driver)
        db.commit()
        db.refresh(other_driver)
        other_driver_id = other_driver.id
        other_driver_token = auth.create_access_token(
            {"sub": str(other_driver.id), "ver": other_driver.token_version or 0}
        )
    finally:
        db.close()
    _add_trip(
        other_driver_id,
        role="driver",
        origin="мкр. Асанбай",
        destination="ЦУМ (Центр)",
        time="08:30",
        seats=3,
    )

    # Another driver cannot cold-message a passenger who already has an accepted ride.
    r_other = client.post(
        f"/trips/{pax_trip_id}/inquiries",
        headers=_headers(other_driver_token),
        json={"text": "Здравствуйте!"},
    )
    assert r_other.status_code == 403, r_other.text

    # The accepted driver can start the dialog with their passenger.
    r_accepted = client.post(
        f"/trips/{pax_trip_id}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте!"},
    )
    assert r_accepted.status_code == 200, r_accepted.text


def test_guest_reply_in_existing_thread_does_not_recompute_matches(monkeypatch):
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    _add_trip(ids["pax_a"])

    r_ask = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_a"]),
        json={"text": "Можно с чемоданом?"},
    )
    assert r_ask.status_code == 200, r_ask.text

    def fail_if_recomputed(*args, **kwargs):
        raise AssertionError("existing dialog must not recompute matches")

    monkeypatch.setattr("routers.trips_realtime.trip_pair_matches", fail_if_recomputed)

    r_reply = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_a"]),
        json={"text": "Уточняю: чемодан небольшой"},
    )
    assert r_reply.status_code == 200, r_reply.text


@pytest.mark.parametrize(
    "seats",
    [3, 4, None],
    ids=["explicit", "wider-than-trip", "omitted"],
)
def test_matches_output_and_first_inquiry_permission_agree(seats):
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        pax_c = models.User(name="Группа", phone="+996555440004")
        db.add(pax_c)
        db.commit()
        db.refresh(pax_c)
        pax_c_id = pax_c.id
        db.add_all(
            [
                models.Trip(
                    user_id=ids["pax_a"],
                    role="passenger",
                    origin="мкр. Асанбай",
                    destination="ЦУМ (Центр)",
                    time="08:30",
                    date=today,
                    seats=1,
                    status="active",
                ),
                # Same route and time, but outside the driver's seat capacity.
                models.Trip(
                    user_id=pax_c_id,
                    role="passenger",
                    origin="мкр. Асанбай",
                    destination="ЦУМ (Центр)",
                    time="08:30",
                    date=today,
                    seats=4,
                    status="active",
                ),
                models.Trip(
                    user_id=ids["pax_b"],
                    role="passenger",
                    origin="Кара-Балта",
                    destination="Ош",
                    time="20:00",
                    date=today,
                    seats=1,
                    status="active",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    params = {
        "role": "driver",
        "origin": "мкр. Асанбай",
        "destination": "ЦУМ (Центр)",
        "time": "08:30",
        "date": today,
    }
    if seats is not None:
        params["seats"] = seats
    r_matches = client.get(
        "/trips/matches",
        headers=_headers(tokens["driver"]),
        params=params,
    )
    assert r_matches.status_code == 200, r_matches.text
    matched_user_ids = {trip["user_id"] for trip in r_matches.json()}
    assert matched_user_ids == {ids["pax_a"]}

    # The passenger from the match list can be contacted first.
    r_in = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте, я по пути", "asker_id": ids["pax_a"]},
    )
    assert r_in.status_code == 200, r_in.text

    # A passenger outside the match list cannot be contacted first.
    r_out = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": ids["pax_b"]},
    )
    assert r_out.status_code == 403, r_out.text

    # Same route/time, but the party does not fit the driver's seats: the
    # search excludes it, so the first-message permission must exclude it too.
    r_seats = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": pax_c_id},
    )
    assert r_seats.status_code == 403, r_seats.text


def test_seat_limit_follows_own_listing_not_address_spelling_or_row_order():
    """Search must resolve seats the way the first-message check does.

    The driver has two similar listings with different capacities, and the
    search spells the address differently.  Row order must not decide the seat
    limit, and a differently spelled address must still find the listing: the
    older row is the smaller car, so a row-order pick would show the party of
    two while the first-message check rejects it.
    """
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        # Created first, so it has the lower id: the smaller car.
        small_trip = models.Trip(
            user_id=ids["driver"],
            role="driver",
            origin="Асанбай",
            destination="ЦУМ",
            time="08:30",
            date=today,
            seats=1,
            seats_taken=0,
            status="active",
        )
        db.add(small_trip)
        db.commit()
        db.refresh(small_trip)
        small_trip_id = small_trip.id

        # Created later: the three-seat listing from the seed, also similar.
        big_trip = models.Trip(
            user_id=ids["driver"],
            role="driver",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=today,
            seats=3,
            seats_taken=0,
            status="active",
        )
        party = models.User(name="Вдвоём", phone="+996555440005")
        db.add_all([big_trip, party])
        db.commit()
        db.refresh(big_trip)
        db.refresh(party)
        big_trip_id = big_trip.id
        party_id = party.id
        db.add(
            models.Trip(
                user_id=party_id,
                role="passenger",
                origin="мкр. Асанбай",
                destination="ЦУМ (Центр)",
                time="08:30",
                date=today,
                seats=2,
                status="active",
            )
        )
        db.commit()
    finally:
        db.close()

    params = {
        "role": "driver",
        "origin": "Асанбай",
        "destination": "ЦУМ",
        "time": "08:30",
        "date": today,
    }

    # Without a named listing, the smallest matching car decides: the party of
    # two is not offered, and the first message from that car is rejected too.
    r_unpinned = client.get(
        "/trips/matches", headers=_headers(tokens["driver"]), params=params
    )
    assert r_unpinned.status_code == 200, r_unpinned.text
    assert party_id not in {trip["user_id"] for trip in r_unpinned.json()}
    r_reject = client.post(
        f"/trips/{small_trip_id}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": party_id},
    )
    assert r_reject.status_code == 403, r_reject.text

    # Pinned to the three-seat listing, the same party is offered, and the
    # first message from that listing is allowed.
    r_pinned = client.get(
        "/trips/matches",
        headers=_headers(tokens["driver"]),
        params={**params, "my_trip_id": big_trip_id},
    )
    assert r_pinned.status_code == 200, r_pinned.text
    assert party_id in {trip["user_id"] for trip in r_pinned.json()}
    r_accept = client.post(
        f"/trips/{big_trip_id}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": party_id},
    )
    assert r_accept.status_code == 200, r_accept.text


def test_pinned_trip_outside_query_cannot_widen_seats():
    """``my_trip_id`` must be the searcher's own listing on this route.

    A foreign listing or the searcher's listing on another route has different
    seats, so trusting the pinned id would offer a party of four while the
    first message from the matching three-seat trip is rejected.
    """
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        foreign = models.User(name="Чужой водитель", phone="+996555440006")
        party = models.User(name="Вчетвером", phone="+996555440007")
        db.add_all([foreign, party])
        db.commit()
        db.refresh(foreign)
        db.refresh(party)
        foreign_id = foreign.id
        party_id = party.id

        # Same route and time, but owned by another user: eight seats.
        foreign_trip = models.Trip(
            user_id=foreign_id,
            role="driver",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=today,
            seats=8,
            seats_taken=0,
            status="active",
        )
        # The searcher's own listing, but on a different route: also eight.
        off_route_trip = models.Trip(
            user_id=ids["driver"],
            role="driver",
            origin="Кара-Балта",
            destination="Ош",
            time="20:00",
            date=today,
            seats=8,
            seats_taken=0,
            status="active",
        )
        db.add_all([foreign_trip, off_route_trip])
        db.commit()
        db.refresh(foreign_trip)
        db.refresh(off_route_trip)
        foreign_trip_id = foreign_trip.id
        off_route_trip_id = off_route_trip.id

        db.add(
            models.Trip(
                user_id=party_id,
                role="passenger",
                origin="мкр. Асанбай",
                destination="ЦУМ (Центр)",
                time="08:30",
                date=today,
                seats=4,
                status="active",
            )
        )
        db.commit()
    finally:
        db.close()

    params = {
        "role": "driver",
        "origin": "Асанбай",
        "destination": "ЦУМ",
        "time": "08:30",
        "date": today,
    }
    for pinned_trip_id in (foreign_trip_id, off_route_trip_id):
        response = client.get(
            "/trips/matches",
            headers=_headers(tokens["driver"]),
            params={**params, "my_trip_id": pinned_trip_id},
        )
        assert response.status_code == 200, response.text
        assert party_id not in {trip["user_id"] for trip in response.json()}

    # The matching listing in the seed has three seats, so the party of four
    # cannot be contacted first either: both sides of the rule agree.
    r_reject = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": party_id},
    )
    assert r_reject.status_code == 403, r_reject.text


def test_unpinned_passenger_seat_limit_uses_the_largest_party():
    """Without a pin, the passenger side needs room for every own listing.

    A passenger with one-person and four-person listings must not see a driver
    with three free seats: the first message from the four-person listing would
    be rejected.  Pinning the one-person listing narrows the requirement and
    the same driver becomes visible.
    """
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        small = models.Trip(
            user_id=ids["pax_a"],
            role="passenger",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=today,
            seats=1,
            status="active",
        )
        large = models.Trip(
            user_id=ids["pax_a"],
            role="passenger",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=today,
            seats=4,
            status="active",
        )
        db.add_all([small, large])
        db.commit()
        db.refresh(small)
        small_id = small.id
    finally:
        db.close()

    params = {
        "role": "passenger",
        "origin": "мкр. Асанбай",
        "destination": "ЦУМ (Центр)",
        "time": "08:30",
        "date": today,
    }

    # The seeded driver has three seats: too small for the largest listing.
    r_unpinned = client.get(
        "/trips/matches", headers=_headers(tokens["pax_a"]), params=params
    )
    assert r_unpinned.status_code == 200, r_unpinned.text
    assert ids["trip"] not in {trip["id"] for trip in r_unpinned.json()}

    # Pin the one-person listing: three free seats are enough.
    r_pinned = client.get(
        "/trips/matches",
        headers=_headers(tokens["pax_a"]),
        params={**params, "my_trip_id": small_id},
    )
    assert r_pinned.status_code == 200, r_pinned.text
    assert ids["trip"] in {trip["id"] for trip in r_pinned.json()}


def test_unpinned_search_uses_own_trip_time_and_date():
    """Without a pin, the list must be built from a trip the owner can write from.

    The candidate at 09:20 is within 30 minutes of the 08:55 query but 50
    minutes from the driver's 08:30 trip, so the old query-based search offered
    it while the first message was rejected.  The next-day candidate has the
    same problem with the date.  Both must disappear from the list.
    """
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()
    tomorrow = (date.fromisoformat(today) + timedelta(days=1)).isoformat()

    db = database.SessionLocal()
    try:
        control = models.User(name="Контроль", phone="+996555440008")
        late = models.User(name="Позже", phone="+996555440009")
        next_day = models.User(name="Завтра", phone="+996555440010")
        db.add_all([control, late, next_day])
        db.commit()
        for user in (control, late, next_day):
            db.refresh(user)
        control_id, late_id, next_day_id = control.id, late.id, next_day.id
        db.add_all(
            [
                models.Trip(
                    user_id=control_id,
                    role="passenger",
                    origin="мкр. Асанбай",
                    destination="ЦУМ (Центр)",
                    time="08:45",
                    date=today,
                    seats=1,
                    status="active",
                ),
                models.Trip(
                    user_id=late_id,
                    role="passenger",
                    origin="мкр. Асанбай",
                    destination="ЦУМ (Центр)",
                    time="09:20",
                    date=today,
                    seats=1,
                    status="active",
                ),
                models.Trip(
                    user_id=next_day_id,
                    role="passenger",
                    origin="мкр. Асанбай",
                    destination="ЦУМ (Центр)",
                    time="08:30",
                    date=tomorrow,
                    seats=1,
                    status="active",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    base = {
        "role": "driver",
        "origin": "мкр. Асанбай",
        "destination": "ЦУМ (Центр)",
    }

    # 08:55 query: the control is within the saved trip's window, the 09:20
    # candidate is not.  The list and the first message agree on both.
    r_today = client.get(
        "/trips/matches",
        headers=_headers(tokens["driver"]),
        params={**base, "time": "08:55", "date": today},
    )
    assert r_today.status_code == 200, r_today.text
    assert {trip["user_id"] for trip in r_today.json()} == {control_id}

    r_control = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": control_id},
    )
    assert r_control.status_code == 200, r_control.text

    r_late = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": late_id},
    )
    assert r_late.status_code == 403, r_late.text

    # Query for tomorrow: the driver's only trip is today, so no listing can
    # answer this search.  The list is empty and the first message is rejected.
    r_tomorrow = client.get(
        "/trips/matches",
        headers=_headers(tokens["driver"]),
        params={**base, "time": "08:30", "date": tomorrow},
    )
    assert r_tomorrow.status_code == 200, r_tomorrow.text
    assert r_tomorrow.json() == []

    r_next_day = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": next_day_id},
    )
    assert r_next_day.status_code == 403, r_next_day.text


def test_off_route_only_trip_returns_empty_matches_and_rejects_first_message():
    """A user whose only trip is elsewhere must not see query-route candidates.

    The query describes Асанбай → ЦУМ, but the driver's only listing is
    Кара-Балта → Ош.  No own trip can answer the search, so the list is empty;
    the first message from that listing is rejected as well.
    """
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        driver = models.User(name="Другой маршрут", phone="+996555440011")
        db.add(driver)
        db.commit()
        db.refresh(driver)
        driver_id = driver.id
        driver_token = auth.create_access_token(
            {"sub": str(driver.id), "ver": driver.token_version or 0}
        )

        off_route_trip = models.Trip(
            user_id=driver_id,
            role="driver",
            origin="Кара-Балта",
            destination="Ош",
            time="20:00",
            date=today,
            seats=8,
            seats_taken=0,
            status="active",
        )
        passenger_trip = models.Trip(
            user_id=ids["pax_b"],
            role="passenger",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=today,
            seats=1,
            status="active",
        )
        db.add_all([off_route_trip, passenger_trip])
        db.commit()
        db.refresh(off_route_trip)
        off_route_trip_id = off_route_trip.id
    finally:
        db.close()

    r_matches = client.get(
        "/trips/matches",
        headers=_headers(driver_token),
        params={
            "role": "driver",
            "origin": "мкр. Асанбай",
            "destination": "ЦУМ (Центр)",
            "time": "08:30",
            "date": today,
        },
    )
    assert r_matches.status_code == 200, r_matches.text
    assert r_matches.json() == []

    r_inquiry = client.post(
        f"/trips/{off_route_trip_id}/inquiries",
        headers=_headers(driver_token),
        json={"text": "Здравствуйте", "asker_id": ids["pax_b"]},
    )
    assert r_inquiry.status_code == 403, r_inquiry.text


@pytest.mark.parametrize("closed_status", ["cancelled", "completed"])
def test_closed_own_trip_hides_matches_and_blocks_first_message(closed_status):
    """A trip closed after search must stop offering candidates.

    The driver first sees the passenger while the trip is active.  Cancelling
    or completing the trip then makes the first message impossible; a refreshed
    search must not fall back to stateless results that look contactable.
    """
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        db.add(
            models.Trip(
                user_id=ids["pax_b"],
                role="passenger",
                origin="мкр. Асанбай",
                destination="ЦУМ (Центр)",
                time="08:30",
                date=today,
                seats=1,
                status="active",
            )
        )
        db.commit()
    finally:
        db.close()

    params = {
        "role": "driver",
        "origin": "мкр. Асанбай",
        "destination": "ЦУМ (Центр)",
        "time": "08:30",
        "date": today,
    }
    r_before = client.get(
        "/trips/matches", headers=_headers(tokens["driver"]), params=params
    )
    assert r_before.status_code == 200, r_before.text
    assert ids["pax_b"] in {trip["user_id"] for trip in r_before.json()}

    db = database.SessionLocal()
    try:
        trip = db.get(models.Trip, ids["trip"])
        trip.status = closed_status
        db.commit()
    finally:
        db.close()

    for query in (params, {**params, "my_trip_id": ids["trip"]}):
        r_after = client.get(
            "/trips/matches", headers=_headers(tokens["driver"]), params=query
        )
        assert r_after.status_code == 200, r_after.text
        assert r_after.json() == []

    r_inquiry = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": ids["pax_b"]},
    )
    assert r_inquiry.status_code == 400, r_inquiry.text


def test_reply_to_existing_dialog_does_not_recompute_matches(monkeypatch):
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    _add_trip(ids["pax_a"])

    r_ask = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_a"]),
        json={"text": "Можно с чемоданом?"},
    )
    assert r_ask.status_code == 200, r_ask.text

    def fail_if_recomputed(*args, **kwargs):
        raise AssertionError("existing dialog must not recompute matches")

    monkeypatch.setattr("routers.trips_realtime.trip_pair_matches", fail_if_recomputed)

    r_reply = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Да, можно", "asker_id": ids["pax_a"]},
    )
    assert r_reply.status_code == 200, r_reply.text


def test_inquiry_reply_works_while_trip_is_in_progress():
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    _add_trip(ids["pax_a"])

    db = database.SessionLocal()
    try:
        db.query(models.Trip).filter(models.Trip.id == ids["trip"]).update(
            {"status": "in_progress"}, synchronize_session=False
        )
        db.commit()
    finally:
        db.close()

    r_ask = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_a"]),
        json={"text": "Уже выехали?"},
    )
    assert r_ask.status_code == 200, r_ask.text

    r_reply = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Да, через 5 минут буду", "asker_id": ids["pax_a"]},
    )
    assert r_reply.status_code == 200, r_reply.text


def test_strip_image_metadata_removes_jpeg_exif_and_png_exif_chunks():
    import struct
    import zlib
    from routers.users import _strip_image_metadata

    # Synthetic JPEG: SOI + APP0 (JFIF) + APP1 (EXIF with GPS text) + COM + SOS payload + EOI
    app0_body = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    app0 = b"\xff\xe0" + struct.pack(">H", len(app0_body) + 2) + app0_body
    app1_body = b"Exif\x00\x00GPS_SECRET_COORDS"
    app1 = b"\xff\xe1" + struct.pack(">H", len(app1_body) + 2) + app1_body
    com_body = b"Camera Comment"
    com = b"\xff\xfe" + struct.pack(">H", len(com_body) + 2) + com_body
    sos_and_scan = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x11\x22\xff\xd9"

    raw_jpeg = b"\xff\xd8" + app0 + app1 + com + sos_and_scan
    cleaned_jpeg = _strip_image_metadata(raw_jpeg, "image/jpeg")
    assert cleaned_jpeg.startswith(b"\xff\xd8\xff\xe0")
    assert b"GPS_SECRET_COORDS" not in cleaned_jpeg
    assert b"Camera Comment" not in cleaned_jpeg
    assert sos_and_scan in cleaned_jpeg

    # Synthetic PNG: signature + IHDR + eXIf + tEXt + IDAT + IEND
    def _png_chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    png_sig = b"\x89PNG\r\n\x1a\n"
    raw_png = (
        png_sig
        + _png_chunk(b"IHDR", b"\x00" * 13)
        + _png_chunk(b"eXIf", b"GPS_LAT_42_87")
        + _png_chunk(b"tEXt", b"Software\x00SecretPhone")
        + _png_chunk(b"IDAT", b"\x78\x9c\x63\x00\x00\x00\x02\x00\x01")
        + _png_chunk(b"IEND", b"")
    )
    cleaned_png = _strip_image_metadata(raw_png, "image/png")
    assert cleaned_png.startswith(png_sig)
    assert b"IHDR" in cleaned_png
    assert b"IDAT" in cleaned_png
    assert b"IEND" in cleaned_png
    assert b"GPS_LAT_42_87" not in cleaned_png
    assert b"SecretPhone" not in cleaned_png


def test_driver_matches_and_first_inquiry_respect_seats_taken():
    """Partially or fully booked driver trips must match only remaining seats."""
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        driver_trip = db.get(models.Trip, ids["trip"])
        driver_trip.status = "scheduled"
        driver_trip.seats = 3
        driver_trip.seats_taken = 2  # 1 free seat left

        solo_pax = models.Trip(
            user_id=ids["pax_a"],
            role="passenger",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=today,
            seats=1,
            status="active",
        )
        pair_pax = models.Trip(
            user_id=ids["pax_b"],
            role="passenger",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=today,
            seats=2,
            status="active",
        )
        db.add_all([solo_pax, pair_pax])
        db.commit()
    finally:
        db.close()

    params = {
        "role": "driver",
        "origin": "мкр. Асанбай",
        "destination": "ЦУМ (Центр)",
        "time": "08:30",
        "date": today,
        "my_trip_id": ids["trip"],
    }
    r_partial = client.get("/trips/matches", headers=_headers(tokens["driver"]), params=params)
    assert r_partial.status_code == 200, r_partial.text
    assert {trip["user_id"] for trip in r_partial.json()} == {ids["pax_a"]}

    r_pair_msg = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Места есть?", "asker_id": ids["pax_b"]},
    )
    assert r_pair_msg.status_code == 403, r_pair_msg.text

    r_solo_msg = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Одно место свободно", "asker_id": ids["pax_a"]},
    )
    assert r_solo_msg.status_code == 200, r_solo_msg.text

    # Now fill the last seat: matched with 0 free seats must hide all matches and new cold messages.
    db = database.SessionLocal()
    try:
        driver_trip = db.get(models.Trip, ids["trip"])
        driver_trip.status = "matched"
        driver_trip.seats_taken = 3
        stranger = models.User(name="Третий", phone="+996555440099")
        db.add(stranger)
        db.commit()
        db.refresh(stranger)
        stranger_id = stranger.id
        db.add(
            models.Trip(
                user_id=stranger_id,
                role="passenger",
                origin="мкр. Асанбай",
                destination="ЦУМ (Центр)",
                time="08:30",
                date=today,
                seats=1,
                status="active",
            )
        )
        db.commit()
    finally:
        db.close()

    for query in (
        {k: v for k, v in params.items() if k != "my_trip_id"},
        params,
    ):
        r_full = client.get("/trips/matches", headers=_headers(tokens["driver"]), params=query)
        assert r_full.status_code == 200, r_full.text
        assert r_full.json() == []

    r_full_msg = client.post(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Здравствуйте", "asker_id": stranger_id},
    )
    assert r_full_msg.status_code == 403, r_full_msg.text


def test_past_completed_trip_does_not_block_stateless_search():
    """Old completed trips from yesterday must not lock a returning user out of /trips/matches."""
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()
    yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()

    db = database.SessionLocal()
    try:
        driver_trip = db.get(models.Trip, ids["trip"])
        driver_trip.status = "completed"
        driver_trip.date = yesterday

        db.add(
            models.Trip(
                user_id=ids["pax_a"],
                role="passenger",
                origin="мкр. Асанбай",
                destination="ЦУМ (Центр)",
                time="08:30",
                date=today,
                seats=1,
                status="active",
            )
        )
        db.commit()
    finally:
        db.close()

    r_matches = client.get(
        "/trips/matches",
        headers=_headers(tokens["driver"]),
        params={
            "role": "driver",
            "origin": "мкр. Асанбай",
            "destination": "ЦУМ (Центр)",
            "time": "08:30",
            "date": today,
        },
    )
    assert r_matches.status_code == 200, r_matches.text
    assert {trip["user_id"] for trip in r_matches.json()} == {ids["pax_a"]}


def test_passenger_trip_inquiry_reply_publishes_to_driver_sse_channel(monkeypatch):
    """When a passenger replies to a driver on the passenger's trip, notify the driver SSE channel."""
    ids, tokens = _seed_users()
    client = TestClient(main.app)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        pax_trip = models.Trip(
            user_id=ids["pax_a"],
            role="passenger",
            origin="мкр. Асанбай",
            destination="ЦУМ (Центр)",
            time="08:30",
            date=today,
            seats=1,
            status="active",
        )
        db.add(pax_trip)
        db.commit()
        db.refresh(pax_trip)
        pax_trip_id = pax_trip.id
    finally:
        db.close()

    driver_events = []
    requester_events = []

    async def fake_publish_driver(user_id: int, payload: str):
        driver_events.append((user_id, payload))

    async def fake_publish_requester(user_id: int, payload: str):
        requester_events.append((user_id, payload))

    monkeypatch.setattr("routers.trips_realtime.publish_driver_event", fake_publish_driver)
    monkeypatch.setattr("routers.trips_realtime.publish_requester_event", fake_publish_requester)

    r_ask = client.post(
        f"/trips/{pax_trip_id}/inquiries",
        headers=_headers(tokens["driver"]),
        json={"text": "Могу забрать в 08:30"},
    )
    assert r_ask.status_code == 200, r_ask.text
    assert [uid for uid, _ in requester_events] == [ids["pax_a"]]
    assert driver_events == []

    requester_events.clear()
    r_reply = client.post(
        f"/trips/{pax_trip_id}/inquiries",
        headers=_headers(tokens["pax_a"]),
        json={"text": "Хорошо, жду у остановки", "asker_id": ids["driver"]},
    )
    assert r_reply.status_code == 200, r_reply.text
    assert [uid for uid, _ in driver_events] == [ids["driver"]]
    assert requester_events == []


def test_trip_inquiries_paginate_messages_without_truncation():
    ids, tokens = _seed_users()
    client = TestClient(main.app)

    db = database.SessionLocal()
    try:
        for idx in range(205):
            db.add(
                models.TripInquiry(
                    trip_id=ids["trip"],
                    asker_id=ids["pax_a"],
                    sender_id=ids["pax_a"] if idx % 2 == 0 else ids["driver"],
                    text=f"message-{idx}",
                )
            )
        db.add(
            models.TripInquiry(
                trip_id=ids["trip"],
                asker_id=ids["pax_b"],
                sender_id=ids["pax_b"],
                text="newest-thread-message",
            )
        )
        db.commit()
    finally:
        db.close()

    r_driver = client.get(f"/trips/{ids['trip']}/inquiries", headers=_headers(tokens["driver"]))
    assert r_driver.status_code == 200, r_driver.text
    threads = {thread["asker_id"]: thread for thread in r_driver.json()["threads"]}
    assert set(threads) == {ids["pax_a"], ids["pax_b"]}

    a_thread = threads[ids["pax_a"]]
    a_messages = a_thread["messages"]
    assert len(a_messages) == 50
    assert a_thread["has_more"] is True
    assert a_messages[0]["text"] == "message-155"
    assert a_messages[-1]["text"] == "message-204"

    b_thread = threads[ids["pax_b"]]
    assert b_thread["has_more"] is False
    assert b_thread["messages"][-1]["text"] == "newest-thread-message"

    # Owner pages through one selected thread and recovers every message in order.
    collected = [msg["text"] for msg in a_messages]
    cursor = a_messages[0]["id"]
    while True:
        r_page = client.get(
            f"/trips/{ids['trip']}/inquiries",
            headers=_headers(tokens["driver"]),
            params={"asker_id": ids["pax_a"], "before_id": cursor, "limit": 50},
        )
        assert r_page.status_code == 200, r_page.text
        page_threads = r_page.json()["threads"]
        assert len(page_threads) == 1
        page_thread = page_threads[0]
        assert page_thread["asker_id"] == ids["pax_a"]
        page_messages = page_thread["messages"]
        assert len(page_messages) <= 50
        collected = [msg["text"] for msg in page_messages] + collected
        if not page_thread["has_more"]:
            break
        cursor = page_messages[0]["id"]
    assert collected == [f"message-{idx}" for idx in range(205)]

    # Guest sees only their own latest page and still gets older pages by cursor.
    r_pax = client.get(f"/trips/{ids['trip']}/inquiries", headers=_headers(tokens["pax_a"]))
    assert r_pax.status_code == 200, r_pax.text
    pax_data = r_pax.json()
    assert len(pax_data["threads"]) == 1
    pax_thread = pax_data["threads"][0]
    assert pax_thread["asker_id"] == ids["pax_a"]
    assert len(pax_thread["messages"]) == 50
    assert pax_thread["has_more"] is True

    # Passing another asker_id cannot widen a guest's scope.
    r_pax_b = client.get(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["pax_b"]),
        params={"asker_id": ids["pax_a"], "limit": 10},
    )
    assert r_pax_b.status_code == 200, r_pax_b.text
    b_data = r_pax_b.json()
    assert [thread["asker_id"] for thread in b_data["threads"]] == [ids["pax_b"]]
    assert len(b_data["threads"][0]["messages"]) == 1

    # Exact page boundary: one message with limit=1 has no older page.
    r_exact = client.get(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        params={"asker_id": ids["pax_b"], "limit": 1},
    )
    assert r_exact.status_code == 200, r_exact.text
    exact_thread = r_exact.json()["threads"][0]
    assert len(exact_thread["messages"]) == 1
    assert exact_thread["has_more"] is False

    # limit=0 is rejected by validation instead of loading an unbounded page.
    r_bad_limit = client.get(
        f"/trips/{ids['trip']}/inquiries",
        headers=_headers(tokens["driver"]),
        params={"limit": 0},
    )
    assert r_bad_limit.status_code == 422
