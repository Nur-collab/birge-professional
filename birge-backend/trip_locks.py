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
from datetime import datetime, timedelta
from typing import Iterable, Optional
import json

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

import models
from time_utils import get_bishkek_today_str

_QUOTA_CONSUMING_TRIP_STATUSES = (
    "active",
    "scheduled",
    "matched",
    "in_progress",
    "completed",
)


def count_driver_trips_for_date(
    db: Session,
    user_id: int,
    target_date: str,
) -> int:
    """Count non-cancelled driver trips scheduled for ``target_date``.

    Legacy rows with ``date IS NULL`` count against today's date in Bishkek.
    """
    today_str = get_bishkek_today_str()
    date_filter = (
        or_(models.Trip.date == target_date, models.Trip.date.is_(None))
        if target_date == today_str
        else (models.Trip.date == target_date)
    )
    return int(
        db.query(func.count(models.Trip.id))
        .filter(
            models.Trip.user_id == user_id,
            models.Trip.role == "driver",
            models.Trip.status.in_(_QUOTA_CONSUMING_TRIP_STATUSES),
            date_filter,
        )
        .scalar()
        or 0
    )


def list_trip_participant_ids(
    db: Session,
    trip_id: int,
    exclude_user_id: Optional[int] = None,
) -> list[int]:
    """Return owner and accepted/completed passenger IDs for a trip."""
    trip_owner = db.query(models.Trip.user_id).filter(models.Trip.id == trip_id).scalar()
    recipients: set[int] = set()
    if trip_owner:
        recipients.add(int(trip_owner))
    for (req_id,) in (
        db.query(models.TripRequest.requester_id)
        .filter(
            models.TripRequest.trip_id == trip_id,
            models.TripRequest.status.in_(("accepted", "completed")),
        )
        .all()
    ):
        if req_id:
            recipients.add(int(req_id))
    if exclude_user_id is not None:
        recipients.discard(int(exclude_user_id))
    return sorted(recipients)


def booking_seats_count(
    db: Session,
    requester_trip_id: Optional[int],
    locked_trips: Optional[dict[int, models.Trip]] = None,
) -> int:
    """Return how many seats a passenger trip request consumes (1..8)."""
    if not requester_trip_id:
        return 1
    p_trip = (locked_trips or {}).get(requester_trip_id)
    if p_trip is None:
        p_trip = (
            db.query(models.Trip)
            .filter(models.Trip.id == requester_trip_id)
            .first()
        )
    if not p_trip or p_trip.role != "passenger":
        return 1
    return max(1, min(8, int(p_trip.seats or 1)))


def release_driver_seats(
    db: Session,
    driver_trip_id: int,
    seats_to_release: int,
) -> None:
    """Atomically release ``seats_to_release`` on a driver trip without underflow."""
    count = max(1, int(seats_to_release or 1))
    current_taken = func.coalesce(models.Trip.seats_taken, 0)
    db.query(models.Trip).filter(
        models.Trip.id == driver_trip_id,
        current_taken > 0,
    ).update(
        {
            models.Trip.seats_taken: case(
                (current_taken >= count, current_taken - count),
                else_=0,
            ),
        },
        synchronize_session=False,
    )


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


def lock_user_by_version(
    db: Session,
    user_id: int,
    expected_token_version: int,
) -> Optional[models.User]:
    """Lock the user row by id and reject a session that was revoked or deleted meanwhile."""
    locked = lock_user_rows(db, [user_id]).get(user_id)
    return locked if locked_user_is_current(locked, expected_token_version) else None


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
    return lock_user_by_version(
        db, current_user.id, int(current_user.token_version or 0)
    )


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


_BLOCK_CANCEL_STATUSES = ("active", "matched", "scheduled", "in_progress")


def cancel_user_open_trips_and_bookings(
    db: Session,
    target_user: models.User,
    today: str,
    *,
    reject_in_progress: bool = False,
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
            models.Trip.status.in_(_BLOCK_CANCEL_STATUSES),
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
            models.Trip.status.in_(_BLOCK_CANCEL_STATUSES),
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
                if p_trip and p_trip.status in ("active", "matched", "scheduled", "in_progress"):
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
    if reject_in_progress:
        from fastapi import HTTPException

        for req in outgoing_open:
            if req.status == "accepted" and req.trip_id:
                driver_trip = locked_trips.get(req.trip_id)
                if driver_trip is not None and driver_trip.status == "in_progress":
                    raise HTTPException(
                        status_code=409,
                        detail="Finish or cancel your active trip before deleting your account",
                    )
    for req in outgoing_open:
        was_accepted = req.status == "accepted"
        req.status = "cancelled"
        if was_accepted and req.trip_id:
            driver_trip = locked_trips.get(req.trip_id)
            if driver_trip:
                seats_to_release = booking_seats_count(
                    db, req.requester_trip_id, locked_trips
                )
                release_driver_seats(db, driver_trip.id, seats_to_release)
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


def open_trip_ids_for_live_cleanup(
    db: Session,
    user_id: int,
) -> tuple[set[int], set[int]]:
    """Return own open trip IDs and open trip IDs where the user can share location."""
    open_statuses = ("active", "matched", "scheduled", "in_progress")
    own_open_trip_ids = {
        row[0]
        for row in db.query(models.Trip.id)
        .filter(
            models.Trip.user_id == user_id,
            models.Trip.status.in_(open_statuses),
        )
        .all()
    }
    participant_trip_ids = set(own_open_trip_ids)
    participant_trip_ids.update(
        row[0]
        for row in db.query(models.TripRequest.trip_id)
        .join(models.Trip, models.Trip.id == models.TripRequest.trip_id)
        .filter(
            models.TripRequest.requester_id == user_id,
            models.TripRequest.status.in_(("accepted", "completed")),
            models.Trip.status.in_(open_statuses),
        )
        .all()
        if row[0]
    )
    participant_trip_ids.update(
        row[0]
        for row in db.query(models.TripRequest.requester_trip_id)
        .join(models.Trip, models.Trip.id == models.TripRequest.requester_trip_id)
        .filter(
            models.TripRequest.driver_id == user_id,
            models.TripRequest.status.in_(("accepted", "completed")),
            models.TripRequest.requester_trip_id.isnot(None),
            models.Trip.status.in_(open_statuses),
        )
        .all()
        if row[0]
    )
    return own_open_trip_ids, participant_trip_ids


def schedule_next_recurring_trip(
    db: Session,
    completed_trip: models.Trip,
    today_str: str,
) -> Optional[models.Trip]:
    """Create the next scheduled occurrence when a recurring trip completes."""
    if not completed_trip.recurrence_days:
        return None
    weekdays = {
        int(part)
        for part in completed_trip.recurrence_days.split(",")
        if part.strip().isdigit() and 0 <= int(part) <= 6
    }
    if not weekdays:
        return None

    today_date = datetime.strptime(today_str, "%Y-%m-%d").date()
    base_date = today_date
    if completed_trip.date:
        try:
            parsed = datetime.strptime(completed_trip.date, "%Y-%m-%d").date()
            if parsed > base_date:
                base_date = parsed
        except ValueError:
            pass

    next_date_str: Optional[str] = None
    for offset in range(1, 8):
        candidate = base_date + timedelta(days=offset)
        if candidate.weekday() in weekdays:
            next_date_str = candidate.isoformat()
            break
    if not next_date_str:
        return None

    existing = (
        db.query(models.Trip.id)
        .filter(
            models.Trip.user_id == completed_trip.user_id,
            models.Trip.role == completed_trip.role,
            models.Trip.origin == completed_trip.origin,
            models.Trip.destination == completed_trip.destination,
            models.Trip.date == next_date_str,
            models.Trip.time == completed_trip.time,
            models.Trip.status.in_(("active", "scheduled", "matched")),
        )
        .first()
    )
    if existing:
        return None

    if (
        completed_trip.role == "driver"
        and count_driver_trips_for_date(db, completed_trip.user_id, next_date_str) >= 3
    ):
        return None

    default_seats = 1 if completed_trip.role == "passenger" else 3
    next_trip = models.Trip(
        user_id=completed_trip.user_id,
        role=completed_trip.role,
        origin=completed_trip.origin,
        destination=completed_trip.destination,
        origin_lat=completed_trip.origin_lat,
        origin_lng=completed_trip.origin_lng,
        dest_lat=completed_trip.dest_lat,
        dest_lng=completed_trip.dest_lng,
        time=completed_trip.time,
        date=next_date_str,
        seats=completed_trip.seats or default_seats,
        seats_taken=0,
        price_per_seat=completed_trip.price_per_seat or 0,
        price_negotiable=bool(completed_trip.price_negotiable),
        recurrence_days=completed_trip.recurrence_days,
        status="scheduled",
    )
    db.add(next_trip)
    db.flush()
    return next_trip
