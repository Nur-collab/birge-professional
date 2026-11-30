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
