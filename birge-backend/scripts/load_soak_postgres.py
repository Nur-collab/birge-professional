"""Measure p95 latency and connection peaks for the mixed trip flow.

This is a load harness, not a unit test: latency numbers are informational and
never compared to a threshold, so a slow machine reports slower numbers
instead of failing.  It is meant to run manually or from a nightly job against
a disposable PostgreSQL database.

What the numbers mean:

- percentiles cover all completed endpoint calls, including the first cold
  call and domain rejections (ok/rejected counts are printed separately);
- connection counts are sampled every 50 ms from ``pg_stat_activity``; the
  total includes idle connections kept by the SQLAlchemy pool;
- p95 is only meaningful with enough samples, so use a duration that leaves
  room for hundreds of operations;
- workers start at one barrier by default; ``--stagger`` spaces their starts,
  which separates the barrier effect from pool saturation;
- ``--bucket-seconds`` splits the run into buckets, so a long run shows
  whether latency and connections drift over time; an operation counts in
  the bucket where it started, and a bucket with no operations stays in the
  report with empty percentiles, so a stall is visible instead of missing;
- per-user budgets are rolling (600 s for sends, 60 s for accepts), so a
  long run keeps meeting the limiter instead of stopping after one quota;
  ``--send-interval`` paces each passenger so the quota lasts the whole run.

Usage:
    python scripts/load_soak_postgres.py
    python scripts/load_soak_postgres.py --duration 10 --json load.json
    python scripts/load_soak_postgres.py --database-url postgresql://...
    python scripts/load_soak_postgres.py --duration 1800 --passengers 90

Without ``--database-url`` the script starts an ephemeral PostgreSQL server via
``pgserver``.  It exits non-zero only for real failures: a deadlock, an
unexpected (non-4xx) error, or a hung worker.  Seat invariants stay in
``tests/test_postgres_concurrency.py``; this harness measures, it does not
re-test correctness.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import uuid
from collections import defaultdict, deque
from functools import partial
from pathlib import Path
from typing import Any, Callable

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# The application modules create their own engine from DATABASE_URL at import
# time.  Point that engine at a harmless placeholder so the harness can never
# touch a real database that happens to be configured in the environment; the
# measured endpoints receive sessions from the harness engine explicitly.
_PRODUCTION_ENV = (
    os.environ.get("ENVIRONMENT", "").lower() == "production"
    or bool(os.environ.get("RENDER"))
)
os.environ["DATABASE_URL"] = "sqlite:///./_load_harness_placeholder.db"
os.environ["ENVIRONMENT"] = "test"
os.environ["RENDER_EXTERNAL_URL"] = ""
os.environ["REDIS_URL"] = ""

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

import database  # noqa: E402
import models  # noqa: E402
import schemas  # noqa: E402
from routers.trip_requests import respond_to_request, send_trip_request  # noqa: E402
from routers.trips import cancel_trip, update_trip_status  # noqa: E402
from routers.users_privacy import delete_current_user_account  # noqa: E402

OK = "ok"
REJECTED = "rejected"
FAILED = "error"
# trip_request.respond is limited to 60/min per driver; stay just below it.
ACCEPTS_PER_DRIVER = 55
# trip_request.create is limited to 20 per 600 s per user; stay just below it.
CREATE_WINDOW_SECONDS = 600
# trip_request.respond is limited to 60 per 60 s per driver.
ACCEPT_WINDOW_SECONDS = 60
# Connection sampling and idle polling.  Idle workers sleep instead of
# polling the database in a tight loop: those queries are unmeasured harness
# overhead and would inflate the latency of the measured operations.
SAMPLE_INTERVAL_SECONDS = 0.05
IDLE_POLL_SECONDS = 0.1

latencies: dict[str, list[float]] = defaultdict(list)
# (monotonic start, seconds, outcome); bucketed by start time.
timed_samples: list[tuple[float, float, str]] = []
outcomes: dict[str, dict[str, int]] = defaultdict(
    lambda: {OK: 0, REJECTED: 0, FAILED: 0}
)
errors: list[str] = []
deadlocks: list[str] = []
state_lock = threading.Lock()


def _postgres_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg2://", 1)
    if url.startswith("postgresql://") and not url.startswith("postgresql+"):
        return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    return url


def _safe_target(url: str) -> str:
    return url.rsplit("@", 1)[-1] if "@" in url else url


def _record(name: str, exc: BaseException) -> None:
    message = f"{name}: {type(exc).__name__}: {exc}"
    with state_lock:
        if "deadlock" in str(exc).lower() or type(exc).__name__ == "DeadlockDetected":
            deadlocks.append(message)
        else:
            errors.append(message)


def _timed(name: str, call: Callable[[], Any]) -> Any:
    """Run one operation and record its latency and outcome."""
    started_at = time.monotonic()
    perf_started = time.perf_counter()
    try:
        value = call()
    except BaseException as exc:  # noqa: BLE001 - classified below
        elapsed = time.perf_counter() - perf_started
        status = getattr(exc, "status_code", None)
        kind = REJECTED if isinstance(status, int) and 400 <= status < 500 else FAILED
        with state_lock:
            latencies[name].append(elapsed)
            outcomes[name][kind] += 1
            timed_samples.append((started_at, elapsed, kind))
        if kind == FAILED:
            _record(name, exc)
        return None
    elapsed = time.perf_counter() - perf_started
    with state_lock:
        latencies[name].append(elapsed)
        outcomes[name][OK] += 1
        timed_samples.append((started_at, elapsed, OK))
    return value


def _percentile_ms(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * quantile)))
    return round(ordered[index] * 1000, 1)


def _format_ms(value: float | None) -> str:
    return "-" if value is None else f"{value}ms"


def _bucket_index(now: float, started: float, bucket_seconds: float) -> int:
    return max(0, int((now - started) // bucket_seconds))


def _bucket_report(
    samples: list[tuple[float, float, str]],
    started: float,
    bucket_seconds: float,
    bucket_peaks: dict[int, dict[str, int]],
) -> list[dict[str, Any]]:
    # Start from the sampled buckets too: a bucket with no completed
    # operations is exactly where a stall would show up.
    grouped: dict[int, dict[str, Any]] = {
        index: {"latencies": [], OK: 0, REJECTED: 0, FAILED: 0}
        for index in bucket_peaks
    }
    for timestamp, elapsed, kind in samples:
        index = _bucket_index(timestamp, started, bucket_seconds)
        bucket = grouped.setdefault(
            index,
            {"latencies": [], OK: 0, REJECTED: 0, FAILED: 0},
        )
        bucket["latencies"].append(elapsed)
        bucket[kind] += 1
    report = []
    for index in sorted(grouped):
        bucket = grouped[index]
        values = bucket["latencies"]
        report.append({
            "offset_seconds": round(index * bucket_seconds, 3),
            "operations": len(values),
            "ok": bucket[OK],
            "rejected": bucket[REJECTED],
            "errors": bucket[FAILED],
            "p50_ms": _percentile_ms(values, 0.50),
            "p95_ms": _percentile_ms(values, 0.95),
            "p99_ms": _percentile_ms(values, 0.99),
            "connections": bucket_peaks.get(index, {}),
        })
    return report


def _make_user(db: Session, name: str) -> models.User:
    user = models.User(
        name=name,
        phone=f"+996{uuid.uuid4().int % 1_000_000_000:09d}",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _make_trip(
    db: Session,
    user: models.User,
    *,
    role: str = "driver",
    seats: int = 3,
) -> models.Trip:
    trip = models.Trip(
        user_id=user.id,
        role=role,
        origin="Ала-Арча",
        destination="ЦУМ",
        time="08:15",
        date=None,
        status="active",
        seats=seats,
        seats_taken=0,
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
    requester_trip: models.Trip,
    status: str,
) -> models.TripRequest:
    request = models.TripRequest(
        trip_id=trip.id,
        requester_trip_id=requester_trip.id,
        requester_id=passenger.id,
        driver_id=trip.user_id,
        status=status,
    )
    db.add(request)
    db.commit()
    db.refresh(request)
    return request


def _send(factory, trip_id: int, passenger_id: int, search_id: int):
    with factory() as db:
        passenger = db.get(models.User, passenger_id)
        assert passenger is not None
        return asyncio.run(send_trip_request(
            schemas.TripRequestCreate(
                trip_id=trip_id,
                requester_trip_id=search_id,
            ),
            current_user=passenger,
            db=db,
        ))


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


def _delete_trip(factory, trip_id: int, owner_id: int):
    with factory() as db:
        owner = db.get(models.User, owner_id)
        assert owner is not None
        return asyncio.run(cancel_trip(
            trip_id,
            current_user=owner,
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


def _accepted_trip(factory, passenger_ids: list[int]) -> tuple[int, int] | None:
    with factory() as db:
        row = (
            db.query(models.TripRequest.trip_id, models.TripRequest.requester_id)
            .filter(
                models.TripRequest.requester_id.in_(passenger_ids),
                models.TripRequest.status == "accepted",
            )
            .order_by(models.TripRequest.id)
            .first()
        )
    return (row[0], row[1]) if row else None


def _pending_request(factory, trip_id: int) -> int | None:
    with factory() as db:
        row = (
            db.query(models.TripRequest.id)
            .filter(
                models.TripRequest.trip_id == trip_id,
                models.TripRequest.status == "pending",
            )
            .order_by(models.TripRequest.id)
            .first()
        )
    return row[0] if row else None


def _passenger_worker(
    factory,
    group: list[tuple[int, int]],
    driver_trip_ids: list[int],
    started: float,
    deadline: float,
    sends_per_passenger: int,
    send_interval: float,
    seed: int,
    deleted_searches: set[int],
) -> None:
    if not group:
        return
    local = random.Random(seed)
    group_ids = [passenger_id for passenger_id, _ in group]
    # Rolling 600 s send budget per passenger, matching the limiter's sliding
    # window: a fixed reset at an arbitrary boundary could burst past it.
    send_times: dict[int, deque[float]] = {
        passenger_id: deque() for passenger_id, _ in group
    }
    next_send = {
        passenger_id: started + local.uniform(0.0, send_interval)
        for passenger_id, _ in group
    }
    while time.monotonic() < deadline:
        now = time.monotonic()
        with state_lock:
            deleted = set(deleted_searches)
        ready = []
        for passenger_id, search_id in group:
            if search_id in deleted:
                continue
            times = send_times[passenger_id]
            while times and now - times[0] >= CREATE_WINDOW_SECONDS:
                times.popleft()
            if len(times) >= sends_per_passenger:
                continue
            if send_interval > 0 and next_send[passenger_id] > now:
                continue
            ready.append((passenger_id, search_id))
        if ready:
            passenger_id, search_id = local.choice(ready)
            if send_interval > 0:
                next_send[passenger_id] = now + send_interval
            _timed("send", partial(
                _send,
                factory,
                local.choice(driver_trip_ids),
                passenger_id,
                search_id,
            ))
            # Recorded after the call: the limiter's own timestamp is earlier,
            # so the oldest send is always really out of the window.
            send_times[passenger_id].append(time.monotonic())
        accepted = _accepted_trip(factory, group_ids)
        if accepted:
            _timed("cancel", partial(
                _cancel_ride, factory, accepted[0], accepted[1],
            ))
        elif not ready:
            # Nothing to do: idle instead of polling the database tightly.
            time.sleep(
                min(IDLE_POLL_SECONDS, max(0.0, deadline - time.monotonic())),
            )


def _driver_worker(
    factory,
    driver_id: int,
    trip_id: int,
    deadline: float,
    max_attempts: int,
) -> None:
    accept_times: deque[float] = deque()
    while time.monotonic() < deadline:
        now = time.monotonic()
        while accept_times and now - accept_times[0] >= ACCEPT_WINDOW_SECONDS:
            accept_times.popleft()
        if len(accept_times) >= max_attempts:
            # The rolling minute frees a slot as its oldest attempt expires.
            time.sleep(min(
                ACCEPT_WINDOW_SECONDS - (now - accept_times[0]),
                max(0.0, deadline - now),
            ))
            continue
        request_id = _pending_request(factory, trip_id)
        if request_id is None:
            time.sleep(
                min(IDLE_POLL_SECONDS, max(0.0, deadline - time.monotonic())),
            )
            continue
        accept_times.append(now)
        _timed("accept", partial(_accept, factory, request_id, driver_id))


def _maintenance_worker(
    factory,
    passenger_specs: list[tuple[int, int]],
    ghost_id: int,
    deadline: float,
    seed: int,
    deleted_searches: set[int],
    report: dict[str, Any],
) -> None:
    local = random.Random(seed)
    passenger_id, search_id = local.choice(passenger_specs)
    time.sleep(min(0.2, max(0.05, deadline - time.monotonic()) / 3))
    result = _timed("delete_trip", partial(
        _delete_trip, factory, search_id, passenger_id,
    ))
    if result is not None:
        with state_lock:
            deleted_searches.add(search_id)
    time.sleep(min(0.2, max(0.05, deadline - time.monotonic()) / 3))
    account = _timed("delete_account", partial(_delete_account, factory, ghost_id))
    if isinstance(account, dict):
        report["released_bookings"] = account.get("released_bookings")


def _run_worker(worker: Callable[..., None], *args: Any) -> None:
    try:
        worker(*args)
    except BaseException as exc:  # noqa: BLE001 - surfaced through the report
        _record("worker", exc)


def _connection_peaks(
    total: int,
    active: int,
    idle_in_tx: int,
    pool,
) -> dict[str, int]:
    return {
        "peak_connections": total,
        "peak_active": active,
        "peak_idle_in_transaction": idle_in_tx,
        "peak_pool_checked_out": pool.checkedout(),
        "peak_pool_overflow": pool.overflow(),
    }


def _merge_peaks(target: dict[str, int], snapshot: dict[str, int]) -> None:
    for key, value in snapshot.items():
        target[key] = max(target.get(key, 0), value)


def _sample_connections(
    sampler_engine,
    pool,
    stop: threading.Event,
    peaks: dict[str, int],
    started: float,
    bucket_seconds: float,
    bucket_peaks: dict[int, dict[str, int]],
) -> None:
    try:
        # One long-lived connection, excluded by pid: reconnecting every
        # sample would add load and distort the numbers being measured.
        # AUTOCOMMIT is required: inside a long transaction pg_stat_activity
        # does not see backends that connected after the transaction started.
        with sampler_engine.connect().execution_options(
            isolation_level="AUTOCOMMIT",
        ) as conn:
            sampler_pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
            while not stop.is_set():
                try:
                    total, active, idle_in_tx = conn.execute(
                        text(
                            """
                            SELECT count(*),
                                   count(*) FILTER (WHERE state = 'active'),
                                   count(*) FILTER (
                                       WHERE state LIKE 'idle in transaction%'
                                   )
                            FROM pg_stat_activity
                            WHERE datname = current_database()
                              AND pid <> :sampler_pid
                            """
                        ),
                        {"sampler_pid": sampler_pid},
                    ).one()
                    with state_lock:
                        snapshot = _connection_peaks(
                            total, active, idle_in_tx, pool,
                        )
                        _merge_peaks(peaks, snapshot)
                        bucket = bucket_peaks.setdefault(
                            _bucket_index(
                                time.monotonic(), started, bucket_seconds,
                            ),
                            {},
                        )
                        _merge_peaks(bucket, snapshot)
                except BaseException:  # noqa: BLE001 - never stop the load
                    with state_lock:
                        peaks["sampler_failures"] += 1
                stop.wait(SAMPLE_INTERVAL_SECONDS)
    except BaseException:  # noqa: BLE001 - never stop the load
        with state_lock:
            peaks["sampler_failures"] += 1


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure p95 latency and connection peaks on PostgreSQL.",
    )
    parser.add_argument(
        "--database-url",
        default="",
        help="Disposable PostgreSQL URL; omit to start an ephemeral server.",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=6.0,
        help="Load duration in seconds (default: 6).",
    )
    parser.add_argument(
        "--stagger",
        type=float,
        default=0.0,
        help="Seconds between worker starts; 0 starts all workers at one barrier.",
    )
    parser.add_argument(
        "--bucket-seconds",
        type=float,
        default=30.0,
        help="Width of each time-series bucket in the report (default: 30).",
    )
    parser.add_argument(
        "--passengers",
        type=int,
        default=18,
        help="Passenger users to spread the per-user rate limit over.",
    )
    parser.add_argument(
        "--drivers",
        type=int,
        default=4,
        help="Driver trips that accept requests.",
    )
    parser.add_argument(
        "--sends-per-passenger",
        type=int,
        default=19,
        help="Stay under the 20 req/10 min trip_request.create limit.",
    )
    parser.add_argument(
        "--send-interval",
        type=float,
        default=0.0,
        help=(
            "Minimum seconds between two sends from one passenger; 0 sends "
            "as fast as the rolling 600 s budget allows. About "
            "600 / sends_per_passenger keeps one passenger sending all run."
        ),
    )
    parser.add_argument(
        "--json",
        default="",
        help="Write the report as JSON to this path ('-' for stdout).",
    )
    return parser.parse_args()


def _run_load(args: argparse.Namespace, url: str) -> int:
    if args.bucket_seconds <= 0:
        raise SystemExit("--bucket-seconds must be positive")
    engine = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_recycle=300,
        pool_timeout=30,
        connect_args={
            "connect_timeout": 5,
            "options": "-c statement_timeout=15000",
        },
    )
    sampler_engine = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=1,
        max_overflow=0,
        connect_args={"connect_timeout": 5},
    )
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    database.Base.metadata.create_all(bind=engine)

    with factory() as db:
        drivers = [_make_user(db, f"Load driver {i}") for i in range(args.drivers)]
        trips = [_make_trip(db, driver, seats=2) for driver in drivers]
        passengers = [
            _make_user(db, f"Load passenger {i}") for i in range(args.passengers)
        ]
        searches = [
            _make_trip(db, passenger, role="passenger")
            for passenger in passengers
        ]
        ghost = _make_user(db, "Load ghost")
        ghost_search = _make_trip(db, ghost, role="passenger")
        _make_request(
            db, trips[0], ghost,
            requester_trip=ghost_search,
            status="accepted",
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

    groups = [passenger_specs[index::3] for index in range(3)]
    started = time.monotonic()
    deadline = started + args.duration
    deleted_searches: set[int] = set()
    report: dict[str, Any] = {}
    peaks = {
        "peak_connections": 0,
        "peak_active": 0,
        "peak_idle_in_transaction": 0,
        "peak_pool_checked_out": 0,
        "peak_pool_overflow": 0,
        "sampler_failures": 0,
    }
    bucket_peaks: dict[int, dict[str, int]] = {}
    stop_sampler = threading.Event()
    sampler_thread = threading.Thread(
        target=_sample_connections,
        args=(
            sampler_engine,
            engine.pool,
            stop_sampler,
            peaks,
            started,
            args.bucket_seconds,
            bucket_peaks,
        ),
        daemon=True,
    )

    worker_count = 3 + len(driver_specs) + 1
    barrier = threading.Barrier(worker_count)

    def run(worker: Callable[..., None], delay: float, *worker_args: Any) -> None:
        if args.stagger > 0:
            time.sleep(delay)
        else:
            try:
                barrier.wait(timeout=15)
            except BaseException as exc:  # noqa: BLE001 - surfaced through the report
                _record("barrier", exc)
                return
        _run_worker(worker, *worker_args)

    threads = [
        threading.Thread(
            target=run,
            args=(
                _passenger_worker,
                index * args.stagger,
                factory,
                group,
                [trip_id for _, trip_id in driver_specs],
                started,
                deadline,
                args.sends_per_passenger,
                args.send_interval,
                100 + index,
                deleted_searches,
            ),
            daemon=True,
        )
        for index, group in enumerate(groups)
    ]
    threads.extend(
        threading.Thread(
            target=run,
            args=(
                _driver_worker,
                (3 + index) * args.stagger,
                factory,
                driver_id,
                trip_id,
                deadline,
                ACCEPTS_PER_DRIVER,
            ),
            daemon=True,
        )
        for index, (driver_id, trip_id) in enumerate(driver_specs)
    )
    threads.append(threading.Thread(
        target=run,
        args=(
            _maintenance_worker,
            (3 + len(driver_specs)) * args.stagger,
            factory,
            passenger_specs,
            ghost_id,
            deadline,
            300,
            deleted_searches,
            report,
        ),
        daemon=True,
    ))

    start_mode = (
        f"staggered {args.stagger:g}s" if args.stagger > 0 else "barrier start"
    )
    pacing = (
        f", send interval {args.send_interval:g}s" if args.send_interval > 0 else ""
    )
    print(
        f"[load] {args.drivers} trips, {args.passengers} passengers{pacing}, "
        f"{worker_count} workers ({start_mode}), {args.duration:g}s target; "
        f"caps: {args.sends_per_passenger} sends/passenger per "
        f"{CREATE_WINDOW_SECONDS:g}s, {ACCEPTS_PER_DRIVER} accepts/driver per "
        f"{ACCEPT_WINDOW_SECONDS:g}s (per-user rate limits)",
        flush=True,
    )
    sampler_thread.start()
    for thread in threads:
        thread.start()
    join_deadline = started + args.duration + 30
    for thread in threads:
        thread.join(max(0.0, join_deadline - time.monotonic()))
    hung = any(thread.is_alive() for thread in threads)
    elapsed = time.monotonic() - started
    stop_sampler.set()
    sampler_thread.join(timeout=5)

    ghost_released = report.get("released_bookings")

    with state_lock:
        snapshot_latencies = {name: list(values) for name, values in latencies.items()}
        snapshot_outcomes = {
            name: dict(values) for name, values in outcomes.items()
        }
        snapshot_errors = list(errors)
        snapshot_deadlocks = list(deadlocks)
        snapshot_peaks = dict(peaks)
        snapshot_timed = list(timed_samples)
        snapshot_bucket_peaks = {
            index: dict(values) for index, values in bucket_peaks.items()
        }

    all_latencies = [value for values in snapshot_latencies.values() for value in values]
    print(f"[load] measured {len(all_latencies)} operations in {elapsed:.2f}s")
    for name, values in snapshot_latencies.items():
        if not values:
            continue
        counts = snapshot_outcomes[name]
        print(
            f"[load] {name:<14} n={len(values):<4} ok={counts[OK]:<4} "
            f"rejected={counts[REJECTED]:<4} errors={counts[FAILED]:<3} "
            f"p50={_percentile_ms(values, 0.50)}ms "
            f"p95={_percentile_ms(values, 0.95)}ms "
            f"p99={_percentile_ms(values, 0.99)}ms"
        )
    print(
        f"[load] overall p50={_percentile_ms(all_latencies, 0.50)}ms "
        f"p95={_percentile_ms(all_latencies, 0.95)}ms "
        f"p99={_percentile_ms(all_latencies, 0.99)}ms"
    )
    print(
        "[load] PostgreSQL peak: "
        f"connections={snapshot_peaks['peak_connections']} "
        f"active={snapshot_peaks['peak_active']} "
        f"idle_in_transaction={snapshot_peaks['peak_idle_in_transaction']}"
    )
    print(
        "[load] app pool peak: "
        f"checked_out={snapshot_peaks['peak_pool_checked_out']} "
        f"overflow={snapshot_peaks['peak_pool_overflow']} (pool_size=5 max_overflow=10)"
    )
    bucket_report = _bucket_report(
        snapshot_timed, started, args.bucket_seconds, snapshot_bucket_peaks,
    )
    for bucket in bucket_report:
        connections = bucket["connections"]
        print(
            f"[load] bucket {bucket['offset_seconds']:>5.0f}s "
            f"ops={bucket['operations']:<4} err={bucket['errors']:<2} "
            f"p50={_format_ms(bucket['p50_ms'])} "
            f"p95={_format_ms(bucket['p95_ms'])} "
            f"conns={connections.get('peak_connections', 0)} "
            f"active={connections.get('peak_active', 0)} "
            f"idle_tx={connections.get('peak_idle_in_transaction', 0)}"
        )
    print(
        f"[load] deadlocks={len(snapshot_deadlocks)} "
        f"unexpected_errors={len(snapshot_errors)} "
        f"sampler_failures={snapshot_peaks['sampler_failures']}"
    )
    print(f"[load] deleted account released bookings: {ghost_released}")

    payload = {
        "duration_seconds": round(elapsed, 3),
        "start_stagger_seconds": args.stagger,
        "send_interval_seconds": args.send_interval,
        "bucket_seconds": args.bucket_seconds,
        "workers": worker_count,
        "passengers": args.passengers,
        "drivers": args.drivers,
        "sends_per_passenger": args.sends_per_passenger,
        "accepts_per_driver": ACCEPTS_PER_DRIVER,
        "sampler_interval_ms": int(SAMPLE_INTERVAL_SECONDS * 1000),
        "operations": {
            name: {
                "count": len(values),
                **snapshot_outcomes[name],
                "p50_ms": _percentile_ms(values, 0.50),
                "p95_ms": _percentile_ms(values, 0.95),
                "p99_ms": _percentile_ms(values, 0.99),
            }
            for name, values in snapshot_latencies.items()
        },
        "overall": {
            "count": len(all_latencies),
            "p50_ms": _percentile_ms(all_latencies, 0.50),
            "p95_ms": _percentile_ms(all_latencies, 0.95),
            "p99_ms": _percentile_ms(all_latencies, 0.99),
        },
        "connections": snapshot_peaks,
        "buckets": bucket_report,
        "deleted_account_released_bookings": ghost_released,
        "deadlocks": snapshot_deadlocks,
        "unexpected_errors": snapshot_errors,
        "hung_workers": hung,
    }
    if args.json:
        rendered = json.dumps(payload, ensure_ascii=False, indent=2)
        if args.json == "-":
            print(rendered)
        else:
            Path(args.json).write_text(rendered + "\n", encoding="utf-8")
            print(f"[load] JSON report: {args.json}")

    engine.dispose()
    sampler_engine.dispose()
    failed = bool(hung or snapshot_deadlocks or snapshot_errors)
    print(f"[load] result: {'FAILED' if failed else 'ok'}")
    return 1 if failed else 0


def main() -> int:
    args = _parse_args()
    if args.duration <= 0 or args.passengers <= 0 or args.drivers <= 0:
        raise SystemExit("duration, passengers and drivers must be positive")
    if not 1 <= args.sends_per_passenger <= 19:
        raise SystemExit(
            "sends-per-passenger must be 1..19 to stay under the "
            "20 requests / 10 minutes limit",
        )
    if args.database_url and _PRODUCTION_ENV:
        raise SystemExit("refusing to run against production")

    pg = None
    temp_root: Path | None = None
    url = _postgres_url(args.database_url) if args.database_url else ""
    if not url:
        import pgserver

        temp_root = Path(tempfile.mkdtemp(prefix="birge-load-pg-"))
        pg = pgserver.get_server(temp_root / "data", cleanup_mode="delete")
        url = _postgres_url(pg.get_uri())
        print(f"[load] ephemeral PostgreSQL: {_safe_target(url)}")

    try:
        return _run_load(args, url)
    finally:
        if pg is not None:
            pg.cleanup()
        if temp_root is not None:
            shutil.rmtree(temp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
