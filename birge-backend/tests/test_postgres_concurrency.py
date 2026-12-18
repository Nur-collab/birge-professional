"""Concurrent trip-flow tests that require real PostgreSQL row locks.

SQLite silently ignores ``SELECT ... FOR UPDATE``, so the normal suite cannot
verify lock ordering or contention. These tests are skipped unless
``TEST_POSTGRES_URL`` points at a disposable PostgreSQL database:

    TEST_POSTGRES_URL=postgresql+psycopg2://user:pass@host/db \
        pytest -q tests/test_postgres_concurrency.py

The CI backend job supplies such a database through its PostgreSQL service
container.
"""
from __future__ import annotations

import asyncio
import os
import random
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

import auth
import database
import models
import schemas
import trip_maintenance
from routers.chat import _persist_chat_message
from routers.reviews import create_review
from routers.trip_requests import respond_to_request, send_trip_request
from routers.trips import _persist_rest_trip_message_sync, cancel_trip, update_trip_status
from routers.trips_realtime import _create_trip_inquiry_sync
from routers.users import _save_uploaded_photo_sync
from routers.users_privacy import _delete_account_sync, delete_current_user_account
from time_utils import get_bishkek_now

TEST_POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not TEST_POSTGRES_URL,
    reason="set TEST_POSTGRES_URL to run PostgreSQL concurrency tests",
)


def _postgres_url(url: str) -> str:
    """Use the installed psycopg2 driver for plain Render/CI URLs."""
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg2://", 1)
    if url.startswith("postgresql://") and not url.startswith("postgresql+"):
        return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url


@pytest.fixture(scope="module")
def pg_engine():
    engine = create_engine(
        _postgres_url(TEST_POSTGRES_URL),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={
            "connect_timeout": 5,
            "options": "-c statement_timeout=15000",
        },
    )
    try:
        with engine.begin() as conn:
            database.Base.metadata.drop_all(bind=conn)
            database.Base.metadata.create_all(bind=conn)
        yield engine
    finally:
        with engine.begin() as conn:
            database.Base.metadata.drop_all(bind=conn)
        engine.dispose()


@pytest.fixture()
def pg_factory(pg_engine):
    # Every test gets a clean schema. Sessions created by a test are closed
    # before the next fixture run; a leaked transaction would block this.
    with pg_engine.begin() as conn:
        database.Base.metadata.drop_all(bind=conn)
        database.Base.metadata.create_all(bind=conn)
    yield sessionmaker(bind=pg_engine, autocommit=False, autoflush=False)


def _make_user(db: Session, name: str) -> models.User:
    phone = f"+996{uuid.uuid4().int % 1_000_000_000:09d}"
    user = models.User(name=name, phone=phone)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _make_trip(
    db: Session,
    user: models.User,
    *,
    role: str = "driver",
    seats: int | None = None,
    seats_taken: int = 0,
    status: str = "active",
) -> models.Trip:
    resolved_seats = seats if seats is not None else (1 if role == "passenger" else 3)
    trip = models.Trip(
        user_id=user.id,
        role=role,
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        date=None,
        status=status,
        seats=resolved_seats,
        seats_taken=seats_taken,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip


def _make_request(
    db: Session,
    trip: models.Trip,
    passenger: models.User,
    *,
    requester_trip: models.Trip | None = None,
    status: str = "pending",
) -> models.TripRequest:
    request = models.TripRequest(
        trip_id=trip.id,
        requester_trip_id=requester_trip.id if requester_trip else None,
        requester_id=passenger.id,
        driver_id=trip.user_id,
        status=status,
    )
    db.add(request)
    db.commit()
    db.refresh(request)
    return request


def _accept(factory, request_id: int, driver_id: int):
    with factory() as db:
        driver = db.get(models.User, driver_id)
        assert driver is not None
        return asyncio.run(respond_to_request(
            request_id,
            schemas.TripRequestStatusUpdate(status="accepted"),
            current_user=driver,
            db=db,
        ))


def _send_request(
    factory,
    trip_id: int,
    passenger_id: int,
    requester_trip_id: int | None = None,
):
    with factory() as db:
        passenger = db.get(models.User, passenger_id)
        assert passenger is not None
        return asyncio.run(send_trip_request(
            schemas.TripRequestCreate(
                trip_id=trip_id,
                requester_trip_id=requester_trip_id,
            ),
            current_user=passenger,
            db=db,
        ))


def _delete_trip(factory, trip_id: int, passenger_id: int):
    with factory() as db:
        passenger = db.get(models.User, passenger_id)
        assert passenger is not None
        return asyncio.run(cancel_trip(
            trip_id,
            current_user=passenger,
            db=db,
        ))


def _delete_account(factory, user_id: int):
    with factory() as db:
        user = db.get(models.User, user_id)
        assert user is not None
        return asyncio.run(delete_current_user_account(
            current_user=user,
            db=db,
        ))


def _start_paused_account_deletion(pg_factory, user_id: int):
    """Start deletion and pause before commit, while its user row lock is held."""
    paused = threading.Event()
    release = threading.Event()
    result: dict[str, Any] = {}

    def pause_before_commit(session):
        paused.set()
        if not release.wait(timeout=15):
            raise AssertionError("account deletion was not released")

    def worker() -> None:
        try:
            with pg_factory() as db:
                user = db.get(models.User, user_id)
                assert user is not None
                event.listen(db, "before_commit", pause_before_commit)
                result["value"] = _delete_account_sync(db, user)
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            result["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    assert paused.wait(timeout=10), "account deletion did not reach commit"
    return thread, release, result


def _complete_trip(factory, trip_id: int, driver_id: int):
    with factory() as db:
        driver = db.get(models.User, driver_id)
        assert driver is not None
        return asyncio.run(update_trip_status(
            trip_id,
            schemas.TripStatusUpdate(status="completed"),
            current_user=driver,
            db=db,
        ))


def _cancel_ride(factory, trip_id: int, passenger_id: int):
    with factory() as db:
        passenger = db.get(models.User, passenger_id)
        assert passenger is not None
        return asyncio.run(update_trip_status(
            trip_id,
            schemas.TripStatusUpdate(status="passenger_cancelled"),
            current_user=passenger,
            db=db,
        ))


def _run_concurrently(
    callables: Sequence[Callable[[], Any]],
    *,
    timeout: float = 20.0,
) -> list[tuple[str, Any]]:
    barrier = threading.Barrier(len(callables))
    results: list[tuple[str, Any]] = [("not_started", None) for _ in callables]

    def runner(index: int, call: Callable[[], Any]) -> None:
        try:
            barrier.wait(timeout=5)
            results[index] = ("ok", call())
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            results[index] = ("error", exc)

    threads = [
        threading.Thread(target=runner, args=(index, call), daemon=True)
        for index, call in enumerate(callables)
    ]
    deadline = time.monotonic() + timeout
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    alive = [thread for thread in threads if thread.is_alive()]
    assert not alive, "concurrent operation timed out (possible deadlock)"
    return results


def _wait_for_lock_wait(factory, *, timeout: float = 5.0) -> None:
    """Wait until some session in this disposable DB is blocked on a lock."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with factory() as db:
            waiting = db.execute(
                text("SELECT count(*) FROM pg_locks WHERE NOT granted")
            ).scalar_one()
        if waiting:
            return
        time.sleep(0.05)
    raise AssertionError("worker never reached a PostgreSQL lock wait")


def _assert_no_deadlock(results: Sequence[tuple[str, Any]]) -> None:
    for kind, value in results:
        if kind != "error":
            continue
        message = str(value).lower()
        assert "deadlock" not in message, f"PostgreSQL deadlock: {value}"
        assert type(value).__name__ != "DeadlockDetected", f"PostgreSQL deadlock: {value}"


def test_accept_waits_for_held_driver_trip_lock(pg_factory):
    """A held driver row lock must block accept rather than bypassing the lock."""
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        passenger = _make_user(db, "Passenger")
        trip = _make_trip(db, driver, seats=1)
        search = _make_trip(db, passenger, role="passenger")
        request = _make_request(db, trip, passenger, requester_trip=search)
        driver_id = driver.id
        trip_id = trip.id
        request_id = request.id

    holder = pg_factory()
    holder.query(models.Trip).filter(models.Trip.id == trip_id).with_for_update().one()
    started = threading.Event()
    finished = threading.Event()
    result: dict[str, Any] = {}

    def worker() -> None:
        try:
            with pg_factory() as db:
                driver = db.get(models.User, driver_id)
                assert driver is not None
                started.set()
                result["value"] = asyncio.run(respond_to_request(
                    request_id,
                    schemas.TripRequestStatusUpdate(status="accepted"),
                    current_user=driver,
                    db=db,
                ))
        except BaseException as exc:  # noqa: BLE001 - surfaced through result
            result["error"] = exc
        finally:
            finished.set()

    thread = threading.Thread(target=worker, daemon=True)
    try:
        thread.start()
        assert started.wait(timeout=5), "accept worker did not start"
        time.sleep(0.5)
        assert not finished.is_set(), "accept completed while driver row was locked"
        holder.commit()
    finally:
        holder.rollback()
        holder.close()

    thread.join(timeout=15)
    assert not thread.is_alive(), "accept stayed blocked after the lock was released"
    assert "error" not in result, result

    with pg_factory() as db:
        trip = db.get(models.Trip, trip_id)
        request = db.get(models.TripRequest, request_id)
        assert trip is not None
        assert request is not None
        assert trip.seats_taken == 1
        assert request.status == "accepted"


def test_concurrent_accepts_do_not_overbook_last_seat(pg_factory):
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        first_passenger = _make_user(db, "First")
        second_passenger = _make_user(db, "Second")
        trip = _make_trip(db, driver, seats=1)
        first_search = _make_trip(db, first_passenger, role="passenger")
        second_search = _make_trip(db, second_passenger, role="passenger")
        first_request = _make_request(
            db, trip, first_passenger, requester_trip=first_search,
        )
        second_request = _make_request(
            db, trip, second_passenger, requester_trip=second_search,
        )
        driver_id = driver.id
        trip_id = trip.id
        first_request_id = first_request.id
        second_request_id = second_request.id

    results = _run_concurrently([
        lambda: _accept(pg_factory, first_request_id, driver_id),
        lambda: _accept(pg_factory, second_request_id, driver_id),
    ])
    _assert_no_deadlock(results)
    assert sum(kind == "ok" for kind, _ in results) == 1

    with pg_factory() as db:
        trip = db.get(models.Trip, trip_id)
        requests = (
            db.query(models.TripRequest)
            .filter(models.TripRequest.id.in_((first_request_id, second_request_id)))
            .all()
        )
        assert trip is not None
        assert trip.seats_taken == 1
        # Either request may win the race; only the resulting set is fixed.
        assert {request.status for request in requests} == {"accepted", "declined"}


def test_concurrent_accept_and_search_delete_keep_seats_consistent(pg_factory):
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        passenger = _make_user(db, "Passenger")
        trip = _make_trip(db, driver, seats=1)
        search = _make_trip(db, passenger, role="passenger")
        request = _make_request(db, trip, passenger, requester_trip=search)
        driver_id = driver.id
        passenger_id = passenger.id
        trip_id = trip.id
        search_id = search.id
        request_id = request.id

    results = _run_concurrently([
        lambda: _accept(pg_factory, request_id, driver_id),
        lambda: _delete_trip(pg_factory, search_id, passenger_id),
    ])
    _assert_no_deadlock(results)
    assert results[1][0] == "ok", results

    with pg_factory() as db:
        trip = db.get(models.Trip, trip_id)
        assert trip is not None
        assert trip.seats_taken == 0
        assert db.get(models.Trip, search_id).status == "cancelled"
        assert db.get(models.TripRequest, request_id).status == "cancelled"


def test_concurrent_cancel_and_account_delete_keep_seats_consistent(pg_factory):
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        passenger = _make_user(db, "Passenger")
        trip = _make_trip(db, driver, seats=1, seats_taken=1, status="matched")
        search = _make_trip(db, passenger, role="passenger", status="matched")
        request = _make_request(
            db, trip, passenger, requester_trip=search, status="accepted",
        )
        passenger_id = passenger.id
        trip_id = trip.id
        search_id = search.id
        request_id = request.id

    results = _run_concurrently([
        lambda: _cancel_ride(pg_factory, trip_id, passenger_id),
        lambda: _delete_account(pg_factory, passenger_id),
    ])
    _assert_no_deadlock(results)

    with pg_factory() as db:
        trip = db.get(models.Trip, trip_id)
        search = db.get(models.Trip, search_id)
        request = db.get(models.TripRequest, request_id)
        assert trip is not None
        assert trip.seats_taken == 0
        assert search is None or search.status == "cancelled"
        assert request is None or request.status == "cancelled"


def test_concurrent_complete_and_passenger_cancel_are_consistent(pg_factory):
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        passenger = _make_user(db, "Passenger")
        trip = _make_trip(db, driver, seats=1, seats_taken=1, status="matched")
        search = _make_trip(db, passenger, role="passenger", status="matched")
        request = _make_request(
            db, trip, passenger, requester_trip=search, status="accepted",
        )
        driver_id = driver.id
        passenger_id = passenger.id
        trip_id = trip.id
        request_id = request.id

    results = _run_concurrently([
        lambda: _complete_trip(pg_factory, trip_id, driver_id),
        lambda: _cancel_ride(pg_factory, trip_id, passenger_id),
    ])
    _assert_no_deadlock(results)

    with pg_factory() as db:
        trip = db.get(models.Trip, trip_id)
        request = db.get(models.TripRequest, request_id)
        assert trip is not None
        assert request is not None
        if request.status == "completed":
            assert trip.status == "completed"
            assert trip.seats_taken == 1
        elif request.status == "cancelled":
            assert trip.seats_taken == 0
        else:
            pytest.fail(f"unexpected request state after race: {request.status}")


def test_new_request_after_account_delete_snapshot_is_rejected(pg_factory):
    """A request waiting on the actor lock must not commit after deletion."""
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        passenger = _make_user(db, "Passenger")
        other_driver = _make_user(db, "Other driver")
        booked_trip = _make_trip(
            db, driver, seats=1, seats_taken=1, status="matched",
        )
        search = _make_trip(db, passenger, role="passenger", status="matched")
        _make_request(db, booked_trip, passenger, requester_trip=search, status="accepted")
        target_trip = _make_trip(db, other_driver, seats=1)
        target_search = _make_trip(db, passenger, role="passenger")
        passenger_id = passenger.id
        booked_trip_id = booked_trip.id
        target_trip_id = target_trip.id
        target_search_id = target_search.id

    # Hold a trip that account deletion must lock after taking its snapshot.
    # The deletion worker then pauses between the snapshot and its trip locks,
    # exactly the window this regression covers.
    holder = pg_factory()
    holder.query(models.Trip).filter(
        models.Trip.id == booked_trip_id,
    ).with_for_update().one()

    deletion_started = threading.Event()
    deletion_finished = threading.Event()
    send_started = threading.Event()
    send_finished = threading.Event()
    deletion_result: dict[str, Any] = {}
    send_result: dict[str, Any] = {}

    def delete_worker() -> None:
        deletion_started.set()
        try:
            deletion_result["value"] = _delete_account(pg_factory, passenger_id)
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            deletion_result["error"] = exc
        finally:
            deletion_finished.set()

    def send_worker() -> None:
        send_started.set()
        try:
            send_result["value"] = _send_request(
                pg_factory, target_trip_id, passenger_id,
                requester_trip_id=target_search_id,
            )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            send_result["error"] = exc
        finally:
            send_finished.set()

    deletion_thread = threading.Thread(target=delete_worker, daemon=True)
    send_thread = threading.Thread(target=send_worker, daemon=True)
    try:
        deletion_thread.start()
        assert deletion_started.wait(timeout=5)
        _wait_for_lock_wait(pg_factory)
        assert not deletion_finished.is_set(), "deletion passed the held trip lock"

        send_thread.start()
        assert send_started.wait(timeout=5)
        time.sleep(0.3)
        assert not send_finished.is_set(), "new request bypassed the account lock"

        holder.commit()
    finally:
        holder.rollback()
        holder.close()

    deletion_thread.join(timeout=15)
    send_thread.join(timeout=15)
    assert not deletion_thread.is_alive(), "account deletion timed out"
    assert not send_thread.is_alive(), "request worker timed out"
    assert "error" not in deletion_result, deletion_result
    assert "value" in deletion_result, deletion_result
    assert "error" in send_result, send_result
    assert getattr(send_result["error"], "status_code", None) == 401

    with pg_factory() as db:
        assert (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == target_trip_id,
                models.TripRequest.requester_id == passenger_id,
            )
            .count()
            == 0
        )


def test_new_request_after_search_trip_delete_snapshot_is_rejected(pg_factory):
    """A request waiting on the passenger lock cannot use a cancelled search trip."""
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        passenger = _make_user(db, "Passenger")
        other_driver = _make_user(db, "Other driver")
        booked_trip = _make_trip(db, driver, seats=1)
        search = _make_trip(db, passenger, role="passenger")
        pending = _make_request(db, booked_trip, passenger, requester_trip=search)
        target_trip = _make_trip(db, other_driver, seats=1)
        passenger_id = passenger.id
        booked_trip_id = booked_trip.id
        search_id = search.id
        pending_id = pending.id
        target_trip_id = target_trip.id

    # Hold the driver trip that the search-trip deletion must lock after its
    # snapshot.  The deletion then waits before it can remove the search trip.
    holder = pg_factory()
    holder.query(models.Trip).filter(
        models.Trip.id == booked_trip_id,
    ).with_for_update().one()

    deletion_started = threading.Event()
    deletion_finished = threading.Event()
    send_started = threading.Event()
    send_finished = threading.Event()
    deletion_result: dict[str, Any] = {}
    send_result: dict[str, Any] = {}

    def delete_worker() -> None:
        deletion_started.set()
        try:
            deletion_result["value"] = _delete_trip(
                pg_factory, search_id, passenger_id,
            )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            deletion_result["error"] = exc
        finally:
            deletion_finished.set()

    def send_worker() -> None:
        send_started.set()
        try:
            send_result["value"] = _send_request(
                pg_factory, target_trip_id, passenger_id,
                requester_trip_id=search_id,
            )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            send_result["error"] = exc
        finally:
            send_finished.set()

    deletion_thread = threading.Thread(target=delete_worker, daemon=True)
    send_thread = threading.Thread(target=send_worker, daemon=True)
    try:
        deletion_thread.start()
        assert deletion_started.wait(timeout=5)
        _wait_for_lock_wait(pg_factory)
        assert not deletion_finished.is_set(), "search deletion bypassed the held row"

        send_thread.start()
        assert send_started.wait(timeout=5)
        time.sleep(0.3)
        assert not send_finished.is_set(), "new request bypassed the passenger lock"

        holder.commit()
    finally:
        holder.rollback()
        holder.close()

    deletion_thread.join(timeout=15)
    send_thread.join(timeout=15)
    assert not deletion_thread.is_alive(), "search deletion timed out"
    assert not send_thread.is_alive(), "request worker timed out"
    assert "error" not in deletion_result, deletion_result
    assert "value" in deletion_result, deletion_result
    assert "error" in send_result, send_result
    # The soft-deleted search trip still exists, so the request is rejected
    # because the passenger search is no longer active rather than as a 404.
    assert getattr(send_result["error"], "status_code", None) == 400

    with pg_factory() as db:
        assert db.get(models.Trip, search_id).status == "cancelled"
        assert db.get(models.TripRequest, pending_id).status == "cancelled"
        assert (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == target_trip_id,
                models.TripRequest.requester_id == passenger_id,
            )
            .count()
            == 0
        )


def test_new_request_after_trip_delete_snapshot_is_rejected(pg_factory):
    """A request targeting a trip being soft-deleted cannot be inserted."""
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        passenger = _make_user(db, "Passenger")
        # Active driver trips are no longer hard-deletable. A scheduled trip
        # without accepted passengers still exercises the same delete/request
        # race while remaining a supported cleanup path.
        target_trip = _make_trip(db, driver, seats=1, status="scheduled")
        target_search = _make_trip(db, passenger, role="passenger")
        driver_id = driver.id
        passenger_id = passenger.id
        target_trip_id = target_trip.id
        target_search_id = target_search.id

    holder = pg_factory()
    holder.query(models.Trip).filter(
        models.Trip.id == target_trip_id,
    ).with_for_update().one()

    deletion_started = threading.Event()
    deletion_finished = threading.Event()
    send_started = threading.Event()
    send_finished = threading.Event()
    deletion_result: dict[str, Any] = {}
    send_result: dict[str, Any] = {}

    def delete_worker() -> None:
        deletion_started.set()
        try:
            deletion_result["value"] = _delete_trip(
                pg_factory, target_trip_id, driver_id,
            )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            deletion_result["error"] = exc
        finally:
            deletion_finished.set()

    def send_worker() -> None:
        send_started.set()
        try:
            send_result["value"] = _send_request(
                pg_factory, target_trip_id, passenger_id,
                requester_trip_id=target_search_id,
            )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            send_result["error"] = exc
        finally:
            send_finished.set()

    deletion_thread = threading.Thread(target=delete_worker, daemon=True)
    send_thread = threading.Thread(target=send_worker, daemon=True)
    try:
        deletion_thread.start()
        assert deletion_started.wait(timeout=5)
        _wait_for_lock_wait(pg_factory)
        assert not deletion_finished.is_set(), "trip deletion bypassed the held row"

        send_thread.start()
        assert send_started.wait(timeout=5)
        time.sleep(0.3)
        assert not send_finished.is_set(), "new request bypassed the driver lock"

        holder.commit()
    finally:
        holder.rollback()
        holder.close()

    deletion_thread.join(timeout=15)
    send_thread.join(timeout=15)
    assert not deletion_thread.is_alive(), "trip deletion timed out"
    assert not send_thread.is_alive(), "request worker timed out"
    assert "error" not in deletion_result, deletion_result
    assert "value" in deletion_result, deletion_result
    assert "error" in send_result, send_result
    # The soft-deleted trip remains as a cancelled row, so it is no longer
    # accepting requests instead of disappearing and returning 404.
    assert getattr(send_result["error"], "status_code", None) == 400

    with pg_factory() as db:
        assert db.get(models.Trip, target_trip_id).status == "cancelled"
        assert (
            db.query(models.TripRequest)
            .filter(
                models.TripRequest.trip_id == target_trip_id,
                models.TripRequest.requester_id == passenger_id,
            )
            .count()
            == 0
        )
def test_soak_mixed_flow_keeps_seats_and_avoids_deadlocks(pg_factory):
    """Sustained mixed concurrency must not deadlock or corrupt seat counts.

    Drivers keep accepting, passengers keep sending and cancelling, and a
    maintenance worker deletes a search trip and scrubs an account that holds
    an accepted booking while all of that is in flight.  Domain rejections
    (car full, trip deleted, session revoked) are expected parts of the races;
    deadlocks, lock timeouts and every other database error fail the test.
    """
    with pg_factory() as db:
        drivers = [_make_user(db, f"Driver {index}") for index in range(4)]
        trips = [_make_trip(db, driver, seats=2) for driver in drivers]
        passengers = [_make_user(db, f"Passenger {index}") for index in range(3)]
        searches = [
            _make_trip(db, passenger, role="passenger")
            for passenger in passengers
        ]
        ghost = _make_user(db, "Ghost")
        ghost_search = _make_trip(db, ghost, role="passenger")
        # Give the account being deleted an accepted booking, so deletion has
        # to release a real seat while the other workers are still running.
        ghost_booking = _make_request(
            db, trips[0], ghost, requester_trip=ghost_search, status="accepted",
        )
        trips[0].seats_taken = 1
        db.commit()
        driver_specs = [
            (driver.id, trip.id)
            for driver, trip in zip(drivers, trips, strict=True)
        ]
        passenger_specs = [
            (passenger.id, search.id)
            for passenger, search in zip(passengers, searches, strict=True)
        ]
        ghost_id = ghost.id
        ghost_search_id = ghost_search.id
        ghost_booking_id = ghost_booking.id

    deadlocks: list[str] = []
    unexpected: list[BaseException] = []
    deleted_search_ids: list[int] = []
    counts = {"sent": 0, "accepted": 0, "cancelled": 0, "account_deleted": 0}
    account_result: dict[str, Any] = {}
    counter_lock = threading.Lock()

    def bump(name: str) -> None:
        with counter_lock:
            counts[name] += 1

    def record(exc: BaseException) -> None:
        status = getattr(exc, "status_code", None)
        if isinstance(status, int) and 400 <= status < 500:
            return
        if "deadlock" in str(exc).lower() or type(exc).__name__ == "DeadlockDetected":
            deadlocks.append(f"{type(exc).__name__}: {exc}")
        else:
            unexpected.append(exc)

    def passenger_worker(
        passenger_id: int,
        search_id: int,
        seed: int,
        iterations: int,
    ) -> None:
        local = random.Random(seed)
        for _ in range(iterations):
            trip_id = local.choice(driver_specs)[1]
            try:
                _send_request(
                    pg_factory,
                    trip_id,
                    passenger_id,
                    requester_trip_id=search_id,
                )
                bump("sent")
            except BaseException as exc:  # noqa: BLE001 - classified by record()
                record(exc)
            # Follow the send with a bounded wait for acceptance and cancel
            # it.  Polling instead of one random attempt makes cancellation
            # coverage reliable without serialising the workers.
            try:
                for _ in range(5):
                    with pg_factory() as db:
                        accepted_trip_ids = [
                            row[0]
                            for row in db.query(models.TripRequest.trip_id)
                            .filter(
                                models.TripRequest.requester_id == passenger_id,
                                models.TripRequest.status == "accepted",
                            )
                            .all()
                        ]
                    if accepted_trip_ids:
                        _cancel_ride(
                            pg_factory,
                            local.choice(accepted_trip_ids),
                            passenger_id,
                        )
                        bump("cancelled")
                        break
                    time.sleep(0.01)
            except BaseException as exc:  # noqa: BLE001 - classified by record()
                record(exc)
            time.sleep(local.uniform(0.0, 0.02))

    def driver_worker(
        driver_id: int,
        trip_id: int,
        seed: int,
        attempts: int,
    ) -> None:
        local = random.Random(seed)
        for _ in range(attempts):
            try:
                with pg_factory() as db:
                    pending_ids = [
                        row[0]
                        for row in db.query(models.TripRequest.id)
                        .filter(
                            models.TripRequest.trip_id == trip_id,
                            models.TripRequest.status == "pending",
                        )
                        .all()
                    ]
                if not pending_ids:
                    time.sleep(0.01)
                    continue
                _accept(pg_factory, local.choice(pending_ids), driver_id)
                bump("accepted")
            except BaseException as exc:  # noqa: BLE001 - classified by record()
                record(exc)
            time.sleep(local.uniform(0.0, 0.01))

    def maintenance_worker(seed: int) -> None:
        local = random.Random(seed)
        passenger_id, search_id = local.choice(passenger_specs)
        time.sleep(0.15)
        try:
            _delete_trip(pg_factory, search_id, passenger_id)
            with counter_lock:
                deleted_search_ids.append(search_id)
        except BaseException as exc:  # noqa: BLE001 - classified by record()
            record(exc)
        try:
            account_result.update(_delete_account(pg_factory, ghost_id))
            bump("account_deleted")
        except BaseException as exc:  # noqa: BLE001 - classified by record()
            record(exc)

    worker_count = len(passenger_specs) + len(driver_specs) + 1
    barrier = threading.Barrier(worker_count)

    def run(worker: Callable[..., None], *args: Any) -> None:
        try:
            barrier.wait(timeout=15)
        except BaseException as exc:  # noqa: BLE001 - classified by record()
            record(exc)
            return
        worker(*args)

    threads: list[threading.Thread] = []
    for index, (passenger_id, search_id) in enumerate(passenger_specs):
        threads.append(threading.Thread(
            target=run,
            args=(passenger_worker, passenger_id, search_id, 100 + index, 18),
            daemon=True,
        ))
    for index, (driver_id, trip_id) in enumerate(driver_specs):
        threads.append(threading.Thread(
            target=run,
            args=(driver_worker, driver_id, trip_id, 200 + index, 25),
            daemon=True,
        ))
    threads.append(threading.Thread(
        target=run,
        args=(maintenance_worker, 300),
        daemon=True,
    ))

    for thread in threads:
        thread.start()
    deadline = time.monotonic() + 90
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    assert not any(thread.is_alive() for thread in threads), "soak workers timed out"

    assert not deadlocks, f"PostgreSQL deadlocks under load: {deadlocks}"
    assert not unexpected, f"unexpected errors under load: {unexpected!r}"
    assert counts["sent"] >= 5, counts
    assert counts["accepted"] >= 3, counts
    assert counts["cancelled"] >= 1, counts
    assert counts["account_deleted"] == 1, counts
    assert account_result.get("released_bookings") == 1, account_result
    assert len(deleted_search_ids) == 1, deleted_search_ids

    with pg_factory() as db:
        for _, trip_id in driver_specs:
            trip = db.get(models.Trip, trip_id)
            assert trip is not None
            accepted = (
                db.query(models.TripRequest)
                .filter(
                    models.TripRequest.trip_id == trip_id,
                    models.TripRequest.status == "accepted",
                )
                .count()
            )
            taken = trip.seats_taken or 0
            capacity = trip.seats or 3
            assert 0 <= taken <= capacity, (trip.id, taken, capacity)
            assert taken == accepted, (trip.id, taken, accepted)
            assert (trip.status == "matched") == (
                taken == capacity
            ), (trip.id, trip.status, taken, capacity)

        dangling = (
            db.query(models.TripRequest)
            .outerjoin(
                models.Trip,
                models.Trip.id == models.TripRequest.requester_trip_id,
            )
            .filter(
                models.TripRequest.requester_trip_id.isnot(None),
                models.Trip.id.is_(None),
            )
            .count()
        )
        assert dangling == 0, f"{dangling} requests point at deleted search trips"
        assert db.get(models.Trip, deleted_search_ids[0]).status == "cancelled"
        assert db.get(models.User, ghost_id).name == "Удалённый пользователь"
        ghost_search_row = db.get(models.Trip, ghost_search_id)
        assert ghost_search_row is not None
        assert ghost_search_row.status == "cancelled"
        ghost_booking_row = db.get(models.TripRequest, ghost_booking_id)
        assert ghost_booking_row is not None
        assert ghost_booking_row.status == "cancelled"


def test_concurrent_sms_code_creation_keeps_single_row(pg_factory):
    phone = f"+996{uuid.uuid4().int % 1_000_000_000:09d}"

    def save_code():
        with pg_factory() as db:
            return auth.save_sms_code(phone, "123456", db)

    results = _run_concurrently([save_code, save_code])
    _assert_no_deadlock(results)
    assert any(kind == "ok" for kind, _ in results), results

    with pg_factory() as db:
        rows = db.query(models.SmsCode).filter(models.SmsCode.phone == phone).all()
        assert len(rows) == 1, rows


def test_concurrent_review_and_retention_keep_trust_rating_consistent(
    pg_factory, monkeypatch
):
    monkeypatch.setenv("RETENTION_ENABLED", "true")
    today = get_bishkek_now().date()
    with pg_factory() as db:
        driver = _make_user(db, "Driver")
        old_author = _make_user(db, "Old author")
        recent_author = _make_user(db, "Recent author")
        new_author = _make_user(db, "New author")
        old_trip = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=(today - timedelta(days=400)).isoformat(),
            status="completed",
            seats=3,
            seats_taken=1,
        )
        recent_trip = models.Trip(
            user_id=driver.id,
            role="driver",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=today.isoformat(),
            status="completed",
            seats=3,
            seats_taken=1,
        )
        db.add_all([old_trip, recent_trip])
        db.flush()
        db.add_all(
            [
                models.Review(
                    user_id=driver.id,
                    author_id=old_author.id,
                    author_name=old_author.name,
                    trip_id=old_trip.id,
                    text="Expired review",
                    rating=1,
                ),
                models.Review(
                    user_id=driver.id,
                    author_id=recent_author.id,
                    author_name=recent_author.name,
                    trip_id=recent_trip.id,
                    text="Recent review",
                    rating=4,
                ),
                models.TripRequest(
                    trip_id=recent_trip.id,
                    requester_id=new_author.id,
                    driver_id=driver.id,
                    status="completed",
                ),
            ]
        )
        driver.trust_rating = 1.0
        db.commit()
        driver_id = driver.id
        new_author_id = new_author.id
        recent_trip_id = recent_trip.id

    create_paused = threading.Event()
    release_create = threading.Event()
    review_result: dict[str, Any] = {}

    def create_worker() -> None:
        try:
            with pg_factory() as db:

                def pause_before_commit(session):
                    create_paused.set()
                    assert release_create.wait(timeout=10), (
                        "create_review was not released"
                    )

                event.listen(db, "before_commit", pause_before_commit)
                author = db.get(models.User, new_author_id)
                assert author is not None
                review_result["value"] = create_review(
                    schemas.ReviewCreate(
                        user_id=driver_id,
                        trip_id=recent_trip_id,
                        rating=5,
                        text="New review",
                    ),
                    current_user=author,
                    db=db,
                )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            review_result["error"] = exc

    retention_result: dict[str, Any] = {}

    def retention_worker() -> None:
        try:
            with pg_factory() as db:
                retention_result["value"] = trip_maintenance.apply_data_retention(db)
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            retention_result["error"] = exc

    create_thread = threading.Thread(target=create_worker, daemon=True)
    create_thread.start()
    assert create_paused.wait(timeout=10), "create_review never reached commit"
    retention_thread = threading.Thread(target=retention_worker, daemon=True)
    retention_thread.start()
    try:
        _wait_for_lock_wait(pg_factory)
        # create_review holds the user row lock until its commit, so retention
        # must wait instead of recounting from a stale snapshot.
        time.sleep(0.3)
        assert retention_thread.is_alive(), "retention bypassed the user row lock"
    finally:
        release_create.set()
        create_thread.join(timeout=15)
        retention_thread.join(timeout=15)
    assert not create_thread.is_alive(), "create_review did not finish"
    assert not retention_thread.is_alive(), "retention did not finish"
    assert "error" not in review_result, review_result
    assert "error" not in retention_result, retention_result
    assert retention_result["value"]["deleted_reviews"] == 1

    with pg_factory() as db:
        user = db.get(models.User, driver_id)
        ratings = sorted(
            rating
            for (rating,) in db.query(models.Review.rating)
            .filter(models.Review.user_id == driver_id)
            .all()
        )
        assert user is not None
        assert ratings == [4, 5]
        assert user.trust_rating == pytest.approx(4.5)


def test_chat_message_waits_for_account_deletion_and_is_rejected(
    pg_factory, monkeypatch
):
    """A WS chat write that waits on account deletion must not persist afterward."""
    with pg_factory() as db:
        driver = _make_user(db, "Chat driver")
        trip = _make_trip(db, driver)
        driver_id = driver.id
        trip_id = trip.id
        token_version = int(driver.token_version or 0)

    monkeypatch.setattr("routers.chat.SessionLocal", pg_factory)
    deletion_thread, release_deletion, deletion_result = _start_paused_account_deletion(
        pg_factory, driver_id
    )
    writer_started = threading.Event()
    writer_finished = threading.Event()
    writer_result: dict[str, Any] = {}

    def writer() -> None:
        writer_started.set()
        try:
            writer_result["value"] = _persist_chat_message(
                trip_id, driver_id, "message after deletion", "10:00 AM", token_version
            )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            writer_result["error"] = exc
        finally:
            writer_finished.set()

    writer_thread = threading.Thread(target=writer, daemon=True)
    try:
        writer_thread.start()
        assert writer_started.wait(timeout=5)
        _wait_for_lock_wait(pg_factory)
        time.sleep(0.2)
        assert not writer_finished.is_set(), "chat write bypassed the account row lock"
    finally:
        release_deletion.set()
        deletion_thread.join(timeout=15)
        writer_thread.join(timeout=15)
    assert not deletion_thread.is_alive(), "account deletion timed out"
    assert not writer_thread.is_alive(), "chat writer timed out"
    assert "error" not in deletion_result, deletion_result
    assert "error" not in writer_result, writer_result
    assert writer_result.get("value") is None, writer_result

    with pg_factory() as db:
        assert (
            db.query(models.ChatMessage)
            .filter(models.ChatMessage.trip_id == trip_id)
            .count()
            == 0
        )
        deleted = db.get(models.User, driver_id)
        assert deleted is not None and deleted.phone.startswith("deleted_")


def test_rest_trip_message_waits_for_account_deletion_and_is_rejected(pg_factory):
    """A REST chat write that waits on account deletion must return 401."""
    with pg_factory() as db:
        driver = _make_user(db, "REST chat driver")
        trip = _make_trip(db, driver)
        driver_id = driver.id
        trip_id = trip.id

    deletion_thread, release_deletion, deletion_result = _start_paused_account_deletion(
        pg_factory, driver_id
    )
    writer_started = threading.Event()
    writer_finished = threading.Event()
    writer_result: dict[str, Any] = {}

    def writer() -> None:
        writer_started.set()
        try:
            with pg_factory() as db:
                actor = db.get(models.User, driver_id)
                assert actor is not None
                writer_result["value"] = _persist_rest_trip_message_sync(
                    db, trip_id, actor, "message after deletion", "10:00 AM"
                )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            writer_result["error"] = exc
        finally:
            writer_finished.set()

    writer_thread = threading.Thread(target=writer, daemon=True)
    try:
        writer_thread.start()
        assert writer_started.wait(timeout=5)
        _wait_for_lock_wait(pg_factory)
        time.sleep(0.2)
        assert not writer_finished.is_set(), "REST chat write bypassed the account row lock"
    finally:
        release_deletion.set()
        deletion_thread.join(timeout=15)
        writer_thread.join(timeout=15)
    assert not deletion_thread.is_alive(), "account deletion timed out"
    assert not writer_thread.is_alive(), "REST chat writer timed out"
    assert "error" not in deletion_result, deletion_result
    assert "error" in writer_result, writer_result
    assert getattr(writer_result["error"], "status_code", None) == 401

    with pg_factory() as db:
        assert (
            db.query(models.ChatMessage)
            .filter(models.ChatMessage.trip_id == trip_id)
            .count()
            == 0
        )


def test_trip_inquiry_waits_for_account_deletion_and_is_rejected(pg_factory):
    """An inquiry reply that waits on account deletion must not be inserted."""
    with pg_factory() as db:
        owner = _make_user(db, "Inquiry owner")
        asker = _make_user(db, "Inquiry asker")
        trip = _make_trip(db, owner, seats=3)
        db.add(models.TripInquiry(
            trip_id=trip.id,
            asker_id=asker.id,
            sender_id=asker.id,
            text="Initial question",
        ))
        db.commit()
        owner_id = owner.id
        trip_id = trip.id
        asker_id = asker.id

    deletion_thread, release_deletion, deletion_result = _start_paused_account_deletion(
        pg_factory, owner_id
    )
    writer_started = threading.Event()
    writer_finished = threading.Event()
    writer_result: dict[str, Any] = {}

    def writer() -> None:
        writer_started.set()
        try:
            with pg_factory() as db:
                actor = db.get(models.User, owner_id)
                assert actor is not None
                writer_result["value"] = _create_trip_inquiry_sync(
                    db,
                    trip_id,
                    schemas.TripInquiryCreate(text="Reply after deletion", asker_id=asker_id),
                    actor,
                )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            writer_result["error"] = exc
        finally:
            writer_finished.set()

    writer_thread = threading.Thread(target=writer, daemon=True)
    try:
        writer_thread.start()
        assert writer_started.wait(timeout=5)
        _wait_for_lock_wait(pg_factory)
        time.sleep(0.2)
        assert not writer_finished.is_set(), "inquiry write bypassed the account row lock"
    finally:
        release_deletion.set()
        deletion_thread.join(timeout=15)
        writer_thread.join(timeout=15)
    assert not deletion_thread.is_alive(), "account deletion timed out"
    assert not writer_thread.is_alive(), "inquiry writer timed out"
    assert "error" not in deletion_result, deletion_result
    assert "error" in writer_result, writer_result
    assert getattr(writer_result["error"], "status_code", None) == 401

    with pg_factory() as db:
        rows = (
            db.query(models.TripInquiry)
            .filter(models.TripInquiry.trip_id == trip_id)
            .all()
        )
        assert [row.text for row in rows] == ["Initial question"]


def test_review_waits_for_author_account_deletion_and_is_rejected(pg_factory):
    """A review waiting on the author's account deletion must not be inserted."""
    with pg_factory() as db:
        driver = _make_user(db, "Review driver")
        author = _make_user(db, "Review author")
        trip = _make_trip(db, driver, seats=3, status="completed")
        db.add(models.TripRequest(
            trip_id=trip.id,
            requester_id=author.id,
            driver_id=driver.id,
            status="completed",
        ))
        db.commit()
        driver_id = driver.id
        author_id = author.id
        trip_id = trip.id

    deletion_thread, release_deletion, deletion_result = _start_paused_account_deletion(
        pg_factory, author_id
    )
    writer_started = threading.Event()
    writer_finished = threading.Event()
    writer_result: dict[str, Any] = {}

    def writer() -> None:
        writer_started.set()
        try:
            with pg_factory() as db:
                actor = db.get(models.User, author_id)
                assert actor is not None
                writer_result["value"] = create_review(
                    schemas.ReviewCreate(
                        user_id=driver_id,
                        trip_id=trip_id,
                        rating=5,
                        text="Review after deletion",
                    ),
                    current_user=actor,
                    db=db,
                )
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            writer_result["error"] = exc
        finally:
            writer_finished.set()

    writer_thread = threading.Thread(target=writer, daemon=True)
    try:
        writer_thread.start()
        assert writer_started.wait(timeout=5)
        _wait_for_lock_wait(pg_factory)
        time.sleep(0.2)
        assert not writer_finished.is_set(), "review write bypassed the author account lock"
    finally:
        release_deletion.set()
        deletion_thread.join(timeout=15)
        writer_thread.join(timeout=15)
    assert not deletion_thread.is_alive(), "account deletion timed out"
    assert not writer_thread.is_alive(), "review writer timed out"
    assert "error" not in deletion_result, deletion_result
    assert "error" in writer_result, writer_result
    assert getattr(writer_result["error"], "status_code", None) == 401

    with pg_factory() as db:
        assert (
            db.query(models.Review)
            .filter(models.Review.text == "Review after deletion")
            .count()
            == 0
        )
        target = db.get(models.User, driver_id)
        assert target is not None and target.trust_rating == pytest.approx(5.0)


def test_photo_upload_waits_for_account_deletion_and_is_rejected(pg_factory):
    """A photo URL update must not overwrite a profile scrubbed by deletion."""
    with pg_factory() as db:
        user = _make_user(db, "Photo owner")
        user_id = user.id
        token_version = int(user.token_version or 0)

    deletion_thread, release_deletion, deletion_result = _start_paused_account_deletion(
        pg_factory, user_id
    )
    writer_started = threading.Event()
    writer_finished = threading.Event()
    writer_result: dict[str, Any] = {}

    def writer() -> None:
        writer_started.set()
        try:
            with pg_factory() as db:
                _save_uploaded_photo_sync(
                    db,
                    user_id,
                    token_version,
                    "car_photo",
                    "https://i.ibb.co/demo/after-delete.jpg",
                )
                writer_result["value"] = "saved"
        except BaseException as exc:  # noqa: BLE001 - surfaced to assertions
            writer_result["error"] = exc
        finally:
            writer_finished.set()

    writer_thread = threading.Thread(target=writer, daemon=True)
    try:
        writer_thread.start()
        assert writer_started.wait(timeout=5)
        _wait_for_lock_wait(pg_factory)
        time.sleep(0.2)
        assert not writer_finished.is_set(), "photo update did not wait for the account lock"
    finally:
        release_deletion.set()
        deletion_thread.join(timeout=15)
        writer_thread.join(timeout=15)
    assert not deletion_thread.is_alive(), "account deletion timed out"
    assert not writer_thread.is_alive(), "photo writer timed out"
    assert "error" not in deletion_result, deletion_result
    assert "error" in writer_result, writer_result
    assert getattr(writer_result["error"], "status_code", None) == 401

    with pg_factory() as db:
        deleted = db.get(models.User, user_id)
        assert deleted is not None
        assert deleted.phone.startswith("deleted_")
        assert deleted.photo is None
        assert deleted.car_photo is None


def test_pool_recycle_replaces_expired_backend():
    """pool_recycle must open a new backend instead of reusing an old one.

    The production pool uses ``pool_recycle=300``; the test accelerates the
    limit to one second so the behaviour is checked deterministically instead
    of waiting five minutes.
    """
    engine = create_engine(
        _postgres_url(TEST_POSTGRES_URL),
        pool_size=1,
        max_overflow=0,
        pool_recycle=1,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    try:
        with engine.connect() as conn:
            first_pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
        # SQLAlchemy compares time.time() at checkout and requires the age to
        # be strictly greater than the recycle interval.
        time.sleep(1.2)
        with engine.connect() as conn:
            second_pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
    finally:
        engine.dispose()
    assert second_pid != first_pid


def test_pool_pre_ping_recovers_after_terminated_backend():
    """A backend killed between checkouts is replaced, not surfaced as an error.

    Without ``pool_pre_ping`` the next query on the pooled connection fails;
    the production engine sets it, so the pool must recover by itself.
    """
    url = _postgres_url(TEST_POSTGRES_URL)
    engine = create_engine(
        url,
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    admin_engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            killed_pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
        with admin_engine.connect() as admin:
            assert admin.execute(
                text("SELECT pg_terminate_backend(:pid)"),
                {"pid": killed_pid},
            ).scalar_one()
            # Wait until PostgreSQL has dropped the backend: while it is still
            # listed, the pre-ping could reach it and the next query would fail
            # for the reason the pool is supposed to handle.
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                alive = admin.execute(
                    text("SELECT 1 FROM pg_stat_activity WHERE pid = :pid"),
                    {"pid": killed_pid},
                ).scalar()
                if alive is None:
                    break
                time.sleep(0.05)
        with engine.connect() as conn:
            replacement_pid = conn.execute(
                text("SELECT pg_backend_pid()"),
            ).scalar_one()
        assert replacement_pid != killed_pid
    finally:
        admin_engine.dispose()
        engine.dispose()

