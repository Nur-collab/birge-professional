"""HTTP tests for public showcase profiles, car photo upload, bio/socials, and trip inquiries."""
from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "sqlite:///./_test_birge.db"
os.environ["RENDER_EXTERNAL_URL"] = ""
os.environ["ENVIRONMENT"] = "test"
os.environ["ADMIN_PHONES"] = "+996555000001"

from fastapi.testclient import TestClient

import auth
import database
import main
import models


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_users():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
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

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return _FakeResp()

    monkeypatch.setenv("IMGBB_API_KEY", "test-imgbb-key")
    monkeypatch.setattr("routers.users.httpx.AsyncClient", _FakeClient)

    r_car = client.post(
        "/users/me/car-photo",
        headers=_headers(tokens["driver"]),
        files={"file": ("car.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, "image/png")},
    )
    assert r_car.status_code == 200, r_car.text
    assert r_car.json()["car_photo"] == "https://i.ibb.co/demo/camry.jpg"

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


def test_pre_request_trip_inquiries_are_scoped_per_asker():
    ids, tokens = _seed_users()
    client = TestClient(main.app)

    # Passenger A asks a question before sending any request.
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
