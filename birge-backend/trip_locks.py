"""Deterministic row locks for operations that touch several trips.

Lock order is part of the consistency contract:

1. driver trips, ordered by id;
2. passenger search trips, ordered by id;
3. trip requests.

Every path that changes ``seats_taken`` or synchronizes request/trip statuses
must acquire locks in this order.  SQLite used by local development and tests
ignores ``FOR UPDATE``; callers still use conditional updates for its writes.
"""
from typing import Iterable, Optional

from sqlalchemy.orm import Session

import models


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
