"""Seed deterministic users and a trip fixture for browser E2E tests.

This script is only used by the Playwright harness. It never runs as part of
the application and refuses to touch a production database.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

if os.environ.get("ENVIRONMENT") != "test":
    raise SystemExit("seed_e2e.py requires ENVIRONMENT=test")
if os.environ.get("RENDER"):
    raise SystemExit("seed_e2e.py must not run in production")

database_url = os.environ.get("DATABASE_URL", "")
if not (database_url.startswith("sqlite") or database_url.startswith("postgresql")):
    raise SystemExit("seed_e2e.py expects an isolated SQLite or PostgreSQL database")

import auth  # noqa: E402
import database  # noqa: E402
import models  # noqa: E402
from time_utils import get_bishkek_now  # noqa: E402


def main() -> None:
    auth_file = os.environ.get("E2E_AUTH_FILE")
    if not auth_file:
        raise SystemExit("E2E_AUTH_FILE is required")

    with database.SessionLocal() as db:
        user = db.query(models.User).filter(models.User.phone == "+996555000001").first()
        if user is None:
            user = models.User(
                name="E2E Passenger",
                phone="+996555000001",
                is_verified=True,
                token_version=0,
            )
            db.add(user)
            db.commit()
            db.refresh(user)

        driver = db.query(models.User).filter(models.User.phone == "+996555000002").first()
        if driver is None:
            driver = models.User(
                name="E2E Driver",
                phone="+996555000002",
                is_verified=True,
                photo="https://i.pravatar.cc/150?u=e2e-driver",
                trust_rating=4.9,
                car_model="Toyota Camry",
                car_color="Белый",
                car_plate="01KG777ABC",
                token_version=0,
            )
            db.add(driver)
            db.commit()
            db.refresh(driver)

        trip_user = db.query(models.User).filter(models.User.phone == "+996555000003").first()
        if trip_user is None:
            trip_user = models.User(
                name="E2E Trip Passenger",
                phone="+996555000003",
                is_verified=True,
                password_hash=auth.hash_password("visual1234"),
                token_version=0,
            )
            db.add(trip_user)
            db.commit()
            db.refresh(trip_user)
        elif not trip_user.password_hash:
            trip_user.password_hash = auth.hash_password("visual1234")
            db.commit()

        # A future scheduled driver trip with no free seats and an accepted
        # request gives the dedicated trip passenger a real Trip screen without
        # entering Feed or the active-trip banner. Keeping it off the shared
        # passenger also keeps it out of that user's trip history.
        trip = (
            db.query(models.Trip)
            .filter(
                models.Trip.user_id == driver.id,
                models.Trip.role == "driver",
                models.Trip.status == "scheduled",
            )
            .order_by(models.Trip.id.desc())
            .first()
        )
        if trip is None:
            trip = models.Trip(
                user_id=driver.id,
                role="driver",
                origin="мкр. Асанбай",
                destination="ЦУМ (Центр)",
                origin_lat=42.824,
                origin_lng=74.6305,
                dest_lat=42.8757,
                dest_lng=74.6131,
                time="10:30",
                status="scheduled",
                date=(get_bishkek_now() + timedelta(days=1)).date().isoformat(),
                seats=1,
                seats_taken=1,
                price_per_seat=100,
                price_negotiable=False,
                created_at=datetime.now(UTC).replace(tzinfo=None),
            )
            db.add(trip)
            db.commit()
            db.refresh(trip)

        accepted = db.query(models.TripRequest).filter(
            models.TripRequest.trip_id == trip.id,
            models.TripRequest.requester_id == trip_user.id,
            models.TripRequest.status == "accepted",
        ).first()
        if accepted is None:
            db.add(models.TripRequest(
                trip_id=trip.id,
                requester_id=trip_user.id,
                driver_id=driver.id,
                status="accepted",
                created_at=datetime.now(UTC).isoformat(),
            ))
            db.commit()

        token = auth.create_access_token({
            "sub": user.id,
            "ver": user.token_version or 0,
        })
        payload = {
            "token": token,
            "userId": user.id,
            "passengerTripId": trip.id,
            "tripPhone": "+996555000003",
            "tripPassword": "visual1234",
        }

    path = Path(auth_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    print(f"[E2E] seeded user {payload['userId']} -> {path}")


if __name__ == "__main__":
    main()
