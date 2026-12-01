"""Deterministic row locks for operations that touch several trips.

Lock order is part of the consistency contract:

1. actor/participant users, ordered by id;
2. driver trips, ordered by id;
3. passenger search trips, ordered by id;
4. trip requests.

User locks fence request creation and acceptance against account deletion.
Every path that changes ``seats_taken`` or synchronizes request/trip statuses
must acquire locks in this order.  SQLite used by local development and tests
ignores ``FOR UPDATE``; callers still use conditional updates for its writes.
"""
from typing import Iterable, Optional
import json

from sqlalchemy.orm import Session

import models


def lock_user_rows(
    db: Session,
    user_ids: Iterable[Optional[int]] = (),
) -> dict[int, models.User]:
    """Lock and refresh users, always in ascending id order."""
    clean = sorted({int(user_id) for user_id in user_ids if user_id})
    if not clean:
        return {}
    rows = (
        db.query(models.User)
        .filter(models.User.id.in_(clean))
        .order_by(models.User.id)
        # NO KEY UPDATE serializes our actor/request deletion fence without
        # conflicting with the KEY SHARE lock PostgreSQL takes for trips.user_id
        # foreign keys during a concurrent trip update.
        .with_for_update(key_share=True)
        .populate_existing()
        .all()
    )
    return {row.id: row for row in rows}


def locked_user_is_current(
    locked: Optional[models.User],
    expected_token_version: int,
) -> bool:
    """Whether a refresh-loaded user row still has the expected session version."""
    if locked is None:
        return False
    if (locked.phone or "").startswith("deleted_"):
        return False
    return (locked.token_version or 0) == int(expected_token_version or 0)


def lock_current_user(
    db: Session,
    current_user: models.User,
) -> Optional[models.User]:
    """Lock the actor row and reject a session that was deleted meanwhile.

    An account deletion increments ``token_version`` and replaces the phone
    under the same row lock.  Comparing the refresh-loaded row with the
    dependency-loaded object closes the window where a request that arrived
    before deletion would otherwise commit after it.
    """
    expected_token_version = int(current_user.token_version or 0)
    locked = lock_user_rows(db, [current_user.id]).get(current_user.id)
    return locked if locked_user_is_current(locked, expected_token_version) else None


def lock_trip_rows(
    db: Session,
    *,
    driver_ids: Iterable[Optional[int]] = (),
    passenger_ids: Iterable[Optional[int]] = (),
) -> dict[int, models.Trip]:
    """Lock and refresh trips, always drivers first and ids ascending."""
    locked: dict[int, models.Trip] = {}
    for ids in (driver_ids, passenger_ids):
        clean = sorted({int(trip_id) for trip_id in ids if trip_id})
        if not clean:
            continue
        rows = (
            db.query(models.Trip)
            .filter(models.Trip.id.in_(clean))
            .order_by(models.Trip.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        locked.update({row.id: row for row in rows})
    return locked


def cancel_user_open_trips_and_bookings(
    db: Session,
    target_user: models.User,
    today: str,
) -> tuple[int, int, list[tuple[int, str]], list[tuple[int, str]]]:
    """Cancel all open trips and bookings of ``target_user`` in global lock order.

    Caller must already hold the lock on ``target_user``. Returns
    ``(cancelled_trips, released_bookings, requester_notifications, driver_notifications)``.
    """
    notifications: list[tuple[int, str]] = []
    driver_notifications: list[tuple[int, str]] = []
    cancelled_trips = 0
    released_bookings = 0

    open_trip_hint = (
        db.query(models.Trip)
        .filter(
            models.Trip.user_id == target_user.id,
            models.Trip.status.in_(("active", "matched", "scheduled")),
        )
        .all()
    )
    own_driver_ids = [t.id for t in open_trip_hint if t.role == "driver"]
    own_passenger_ids = [t.id for t in open_trip_hint if t.role == "passenger"]
    outgoing_hint = (
        db.query(models.TripRequest)
        .filter(
            models.TripRequest.requester_id == target_user.id,
            models.TripRequest.status.in_(("pending", "accepted")),
        )
        .all()
    )
    incoming_hint = (
        db.query(models.TripRequest)
        .filter(
            models.TripRequest.trip_id.in_(own_driver_ids),
            models.TripRequest.status == "accepted",
        )
        .order_by(models.TripRequest.id)
        .all()
        if own_driver_ids
        else []
    )
    locked_trips = lock_trip_rows(
        db,
        driver_ids=own_driver_ids + [r.trip_id for r in outgoing_hint],
        passenger_ids=own_passenger_ids + [r.requester_trip_id for r in incoming_hint],
    )

    open_own_trips = (
        db.query(models.Trip)
        .filter(
            models.Trip.user_id == target_user.id,
            models.Trip.status.in_(("active", "matched", "scheduled")),
        )
        .all()
    )
    open_own_trip_ids = [t.id for t in open_own_trips]
    for trip in open_own_trips:
        trip.status = "cancelled"
        trip.seats_taken = 0
        cancelled_trips += 1

    if open_own_trip_ids:
        incoming_open = (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id.in_(open_own_trip_ids),
                models.TripRequest.status.in_(("pending", "accepted")),
            )
            .order_by(models.TripRequest.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        for req in incoming_open:
            was_accepted = req.status == "accepted"
            req.status = "cancelled"
            if was_accepted and req.requester_trip_id:
                p_trip = locked_trips.get(req.requester_trip_id)
                if p_trip and p_trip.status in ("active", "matched", "scheduled"):
                    p_trip.status = (
                        "scheduled" if (p_trip.date and p_trip.date > today) else "active"
                    )
            if was_accepted and req.requester_id:
                notifications.append((
                    req.requester_id,
                    json.dumps({
                        "event": "trip_cancelled",
                        "trip_id": req.trip_id,
                        "driver_name": target_user.name,
                    }),
                ))

    outgoing_open = (
        db.query(models.TripRequest)
        .filter(
            models.TripRequest.requester_id == target_user.id,
            models.TripRequest.status.in_(("pending", "accepted")),
        )
        .order_by(models.TripRequest.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    for req in outgoing_open:
        was_accepted = req.status == "accepted"
        req.status = "cancelled"
        if was_accepted and req.trip_id:
            driver_trip = locked_trips.get(req.trip_id)
            if driver_trip:
                db.query(models.Trip).filter(
                    models.Trip.id == driver_trip.id,
                    models.Trip.seats_taken > 0,
                ).update(
                    {models.Trip.seats_taken: models.Trip.seats_taken - 1},
                    synchronize_session=False,
                )
                db.expire(driver_trip)
                db.refresh(driver_trip)
                if (
                    driver_trip.status == "matched"
                    and (driver_trip.seats_taken or 0) < (driver_trip.seats or 3)
                ):
                    driver_trip.status = (
                        "scheduled"
                        if (driver_trip.date and driver_trip.date > today)
                        else "active"
                    )
                if driver_trip.user_id:
                    driver_notifications.append((
                        driver_trip.user_id,
                        json.dumps({
                            "event": "passenger_cancelled",
                            "trip_id": driver_trip.id,
                            "passenger_name": target_user.name,
                        }),
                    ))
                released_bookings += 1

    return cancelled_trips, released_bookings, notifications, driver_notifications
