"""HTTP tests for the active trips/requests feed."""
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


def _seed_feed() -> tuple[int, str]:
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    today = main.get_bishkek_today_str()

    db = database.SessionLocal()
    try:
        me = models.User(name="Feed Me", phone="+996555330001")
        driver = models.User(
            name="Feed Driver",
            phone="+996555330002",
            car_plate="01KG777AAA",
            trust_rating=4.8,
        )
        passenger = models.User(name="Feed Passenger", phone="+996555330003")
        db.add_all([me, driver, passenger])
        db.commit()
        for user in (me, driver, passenger):
            db.refresh(user)

        db.add_all(
            [
                # Visible driver trip with a custom address that must be masked.
                models.Trip(
                    user_id=driver.id,
                    role="driver",
                    origin="улица Киевская 120",
                    destination="ЦУМ (Центр)",
                    origin_lat=42.8752,
                    origin_lng=74.6011,
                    dest_lat=42.8757,
                    dest_lng=74.6131,
                    time="09:00",
                    date=today,
                    seats=3,
                    seats_taken=1,
                    price_per_seat=100,
                    status="active",
                ),
                # Visible passenger request.
                models.Trip(
                    user_id=passenger.id,
                    role="passenger",
                    origin="мкр. Асанбай",
                    destination="Площадь Ала-Тоо",
                    time="09:30",
                    date=today,
                    seats=1,
                    seats_taken=0,
                    price_per_seat=0,
                    status="active",
                ),
                # Completed, own and full trips must be excluded.
                models.Trip(
                    user_id=driver.id,
                    role="driver",
                    origin="мкр. Джал",
                    destination="ЦУМ (Центр)",
                    time="10:00",
                    date=today,
                    seats=3,
                    seats_taken=0,
                    status="completed",
                ),
                models.Trip(
                    user_id=me.id,
                    role="passenger",
                    origin="мкр. Тунгуч",
                    destination="ЦУМ (Центр)",
                    time="10:30",
                    date=today,
                    seats=1,
                    seats_taken=0,
                    status="active",
                ),
                models.Trip(
                    user_id=driver.id,
                    role="driver",
                    origin="мкр. Восток-5",
                    destination="ЦУМ (Центр)",
                    time="11:00",
                    date=today,
                    seats=2,
                    seats_taken=2,
                    status="active",
                ),
            ]
        )
        db.commit()
        token = auth.create_access_token({"sub": str(me.id), "ver": me.token_version or 0})
        return me.id, token
    finally:
        db.close()


def test_feed_requires_auth():
    client = TestClient(main.app)
    assert client.get("/trips/feed").status_code == 401


def test_feed_returns_active_trips_and_masks_locations():
    _, token = _seed_feed()
    client = TestClient(main.app)

    response = client.get("/trips/feed", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    rows = response.json()

    assert len(rows) == 2
    assert {row["role"] for row in rows} == {"driver", "passenger"}
    assert all(row["location_hidden"] is True for row in rows)
    assert all(row["user"]["car_plate"] is None for row in rows)
    assert all("Киевская" not in row["origin"] for row in rows)

    driver_row = next(row for row in rows if row["role"] == "driver")
    assert driver_row["origin"] == "Площадь Ала-Тоо"
    assert driver_row["destination"] == "ЦУМ (Центр)"


def test_feed_role_filter():
    _, token = _seed_feed()
    client = TestClient(main.app)
    headers = {"Authorization": f"Bearer {token}"}

    drivers = client.get("/trips/feed", params={"role": "driver"}, headers=headers)
    passengers = client.get("/trips/feed", params={"role": "passenger"}, headers=headers)

    assert drivers.status_code == 200
    assert passengers.status_code == 200
    assert [row["role"] for row in drivers.json()] == ["driver"]
    assert [row["role"] for row in passengers.json()] == ["passenger"]
