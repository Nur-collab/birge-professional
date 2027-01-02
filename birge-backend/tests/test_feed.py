"""HTTP tests for the active trips/requests feed."""
from __future__ import annotations

from datetime import datetime, timedelta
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
from routers import trips as trips_router
from time_utils import BISHKEK_TZ


def _seed_feed(monkeypatch=None) -> tuple[int, str]:
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    fixed_now = datetime(2027, 1, 2, 16, 0, tzinfo=BISHKEK_TZ)
    if monkeypatch is not None:
        monkeypatch.setattr(trips_router, "get_bishkek_now", lambda: fixed_now)
    today = fixed_now.date().isoformat()
    tomorrow = (fixed_now.date() + timedelta(days=1)).isoformat()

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
                # Visible driver trip with a custom address that must be masked (future today).
                models.Trip(
                    user_id=driver.id,
                    role="driver",
                    origin="улица Киевская 120",
                    destination="ЦУМ (Центр)",
                    origin_lat=42.8752,
                    origin_lng=74.6011,
                    dest_lat=42.8757,
                    dest_lng=74.6131,
                    time="16:30",
                    date=today,
                    seats=3,
                    seats_taken=1,
                    price_per_seat=100,
                    status="active",
                ),
                # Visible passenger request (tomorrow).
                models.Trip(
                    user_id=passenger.id,
                    role="passenger",
                    origin="мкр. Асанбай",
                    destination="Площадь Ала-Тоо",
                    time="09:30",
                    date=tomorrow,
                    seats=2,
                    seats_taken=0,
                    price_per_seat=0,
                    status="active",
                ),
                # Expired today trip (>20 min past 16:00) must be hidden.
                models.Trip(
                    user_id=driver.id,
                    role="driver",
                    origin="мкр. Юг-2",
                    destination="ЦУМ (Центр)",
                    time="15:00",
                    date=today,
                    seats=3,
                    seats_taken=0,
                    status="active",
                ),
                # Completed, own and full trips must be excluded.
                models.Trip(
                    user_id=driver.id,
                    role="driver",
                    origin="мкр. Джал",
                    destination="ЦУМ (Центр)",
                    time="17:00",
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
                    time="17:30",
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
                    time="18:00",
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


def test_feed_returns_active_trips_and_masks_locations(monkeypatch):
    _, token = _seed_feed(monkeypatch)
    client = TestClient(main.app)

    response = client.get("/trips/feed", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    rows = response.json()

    assert len(rows) == 2
    assert {row["role"] for row in rows} == {"driver", "passenger"}
    assert all(row["location_hidden"] is True for row in rows)
    assert all(row["user"]["car_plate"] is None for row in rows)
    assert all("Киевская" not in row["origin"] for row in rows)
    assert all(row["time"] != "15:00" for row in rows)

    driver_row = next(row for row in rows if row["role"] == "driver")
    assert driver_row["origin"] == "Площадь Ала-Тоо"
    assert driver_row["destination"] == "ЦУМ (Центр)"


def test_feed_role_filter(monkeypatch):
    _, token = _seed_feed(monkeypatch)
    client = TestClient(main.app)
    headers = {"Authorization": f"Bearer {token}"}

    drivers = client.get("/trips/feed", params={"role": "driver"}, headers=headers)
    passengers = client.get("/trips/feed", params={"role": "passenger"}, headers=headers)

    assert drivers.status_code == 200
    assert passengers.status_code == 200
    assert [row["role"] for row in drivers.json()] == ["driver"]
    assert [row["role"] for row in passengers.json()] == ["passenger"]


def test_feed_hides_expired_today_trips_but_safe_near_midnight(monkeypatch):
    _, token = _seed_feed(monkeypatch)
    client = TestClient(main.app)
    headers = {"Authorization": f"Bearer {token}"}

    # At 16:00, 15:00 is expired (>20 min grace).
    resp = client.get("/trips/feed", headers=headers)
    assert resp.status_code == 200
    assert all(row["time"] != "15:00" for row in resp.json())

    # Near midnight (00:10), grace clamping prevents wrapping to 23:50 and hiding today's trips.
    monkeypatch.setattr(trips_router, "get_bishkek_now", lambda: datetime(2027, 1, 2, 0, 10, tzinfo=BISHKEK_TZ))
    resp_midnight = client.get("/trips/feed", headers=headers)
    assert resp_midnight.status_code == 200
    assert any(row["time"] == "15:00" for row in resp_midnight.json())
