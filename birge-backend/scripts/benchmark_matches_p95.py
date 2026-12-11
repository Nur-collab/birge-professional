"""Measure ``GET /trips/matches`` p95 latency on disposable PostgreSQL.

The script seeds a realistic table (10,000 trips by default), calls the route
function directly, and reports percentiles.  A small share of the trips sits on
the searched corridor; the rest are outside it, so the bbox prefilter and page
limit are both exercised.

Usage:
    python scripts/benchmark_matches_p95.py
    python scripts/benchmark_matches_p95.py --trips 20000 --iterations 300
    python scripts/benchmark_matches_p95.py --database-url postgresql://...

Without ``--database-url`` the script starts an ephemeral PostgreSQL server via
``pgserver``.  It never touches a production database.
"""
from __future__ import annotations

import argparse
import inspect
import json
import math
import os
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Importing the app creates its engine from DATABASE_URL.  Point it at a
# harmless placeholder: all measured calls get a session from the harness.
_PRODUCTION_ENV = (
    os.environ.get("ENVIRONMENT", "").lower() == "production"
    or bool(os.environ.get("RENDER"))
)
os.environ["DATABASE_URL"] = "sqlite:///./_match_benchmark_placeholder.db"
os.environ["ENVIRONMENT"] = "test"
os.environ["RENDER_EXTERNAL_URL"] = ""
os.environ["REDIS_URL"] = ""

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import database  # noqa: E402
import models  # noqa: E402
import routers.trips as trips_router  # noqa: E402

# Search query and the corridor trips that match it.
QUERY_ORIGIN = (42.8380, 74.5520)  # ЖК «Ала-Арча»
QUERY_DEST = (42.8757, 74.6131)  # ЦУМ (Центр)
QUERY_LABEL_ORIGIN = "Ала-Арча"
QUERY_LABEL_DEST = "ЦУМ"
QUERY_TIME = "09:00"

# Far clusters keep their route boxes outside the searched corridor.
_FAR_CLUSTERS = (
    ((42.93, 42.97), (74.55, 74.65)),  # north
    ((42.82, 42.88), (74.72, 74.80)),  # east
    ((42.80, 42.86), (74.40, 74.48)),  # west
)


def _postgres_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://") :]
    if url.startswith("postgresql://") and not url.startswith("postgresql+"):
        return "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


def _safe_target(url: str) -> str:
    return url.rsplit("@", 1)[-1] if "@" in url else url


def _percentile_ms(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return round(ordered[index] * 1000.0, 2)


def _make_user(db, name: str, phone: str) -> models.User:
    user = models.User(name=name, phone=phone, is_verified=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _seed(factory, trips: int, near_ratio: float, seed: int) -> int:
    rng = random.Random(seed)
    with factory() as db:
        drivers = [
            _make_user(db, f"Bench driver {index}", f"+996700{index:06d}")
            for index in range(100)
        ]
        near_count = max(1, int(trips * near_ratio))
        near_indexes = set(rng.sample(range(trips), near_count))
        today = trips_router.get_bishkek_today_str()

        rows: list[dict[str, Any]] = []
        for index in range(trips):
            if index in near_indexes:
                origin_lat = QUERY_ORIGIN[0] + rng.uniform(-0.0003, 0.0003)
                origin_lng = QUERY_ORIGIN[1] + rng.uniform(-0.0003, 0.0003)
                dest_lat = QUERY_DEST[0] + rng.uniform(-0.0003, 0.0003)
                dest_lng = QUERY_DEST[1] + rng.uniform(-0.0003, 0.0003)
            else:
                lat_range, lng_range = rng.choice(_FAR_CLUSTERS)
                origin_lat = rng.uniform(*lat_range)
                origin_lng = rng.uniform(*lng_range)
                dest_lat = rng.uniform(*lat_range)
                dest_lng = rng.uniform(*lng_range)
            rows.append(
                {
                    "user_id": drivers[index % len(drivers)].id,
                    "role": "driver",
                    "origin": QUERY_LABEL_ORIGIN,
                    "destination": QUERY_LABEL_DEST,
                    "origin_lat": origin_lat,
                    "origin_lng": origin_lng,
                    "dest_lat": dest_lat,
                    "dest_lng": dest_lng,
                    "time": QUERY_TIME,
                    "status": "active",
                    "date": today,
                    "seats": 3,
                    "seats_taken": 0,
                    "price_per_seat": 0,
                    "price_negotiable": False,
                }
            )
        db.bulk_insert_mappings(models.Trip, rows)
        db.commit()

        searcher = _make_user(db, "Bench searcher", "+996799999999")
        return searcher.id


def _search_kwargs(searcher: models.User, limit: int, offset: int) -> dict[str, Any]:
    today = trips_router.get_bishkek_today_str()
    kwargs: dict[str, Any] = {
        "role": "passenger",
        "origin": QUERY_LABEL_ORIGIN,
        "destination": QUERY_LABEL_DEST,
        "time": QUERY_TIME,
        "date": today,
        "seats": 1,
        "my_trip_id": None,
        "origin_lat": QUERY_ORIGIN[0],
        "origin_lng": QUERY_ORIGIN[1],
        "dest_lat": QUERY_DEST[0],
        "dest_lng": QUERY_DEST[1],
        "current_user": searcher,
    }
    # The old implementation has no page parameters; keep the baseline runnable.
    if "limit" in inspect.signature(trips_router.find_matches).parameters:
        kwargs["limit"] = limit
        kwargs["offset"] = offset
    return kwargs


def _measure(
    factory,
    searcher_id: int,
    iterations: int,
    limit: int,
    offset: int,
) -> tuple[list[float], int]:
    # The benchmark is not a rate-limit test.
    trips_router.enforce_user_limit_sync = lambda *args, **kwargs: None
    latencies: list[float] = []
    returned = 0
    for index in range(iterations):
        with factory() as db:
            searcher = db.get(models.User, searcher_id)
            started = time.perf_counter()
            result = trips_router.find_matches(
                db=db, **_search_kwargs(searcher, limit, offset)
            )
            latencies.append(time.perf_counter() - started)
            returned = len(result)
        if index == 2:
            # Drop the three cold calls from the reported sample.
            latencies.clear()
    return latencies, returned


def _run(args: argparse.Namespace, url: str) -> int:
    engine = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_timeout=30,
        connect_args={"connect_timeout": 5},
    )
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    database.Base.metadata.create_all(bind=engine)
    searcher_id = _seed(factory, args.trips, args.near_ratio, args.seed)
    latencies, returned = _measure(
        factory, searcher_id, args.iterations, args.limit, args.offset
    )
    payload = {
        "database": _safe_target(url),
        "trips": args.trips,
        "near_ratio": args.near_ratio,
        "iterations": len(latencies),
        "limit": args.limit,
        "offset": args.offset,
        "returned": returned,
        "p50_ms": _percentile_ms(latencies, 0.50),
        "p95_ms": _percentile_ms(latencies, 0.95),
        "p99_ms": _percentile_ms(latencies, 0.99),
    }
    print(f"[matches] {args.trips} trips, {len(latencies)} measured calls")
    print(
        f"[matches] returned={returned} p50={payload['p50_ms']}ms "
        f"p95={payload['p95_ms']}ms p99={payload['p99_ms']}ms"
    )
    if args.json:
        Path(args.json).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[matches] JSON report: {args.json}")
    engine.dispose()
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure /trips/matches p95 on disposable PostgreSQL.",
    )
    parser.add_argument("--database-url", default="")
    parser.add_argument("--trips", type=int, default=10_000)
    parser.add_argument("--near-ratio", type=float, default=0.02)
    parser.add_argument("--iterations", type=int, default=200)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--json", default="")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.trips <= 0 or args.iterations <= 0:
        raise SystemExit("trips and iterations must be positive")
    if not 0 <= args.near_ratio <= 1:
        raise SystemExit("near-ratio must be between 0 and 1")
    if args.database_url and _PRODUCTION_ENV:
        raise SystemExit("refusing to run against production")

    pg = None
    temp_root: Path | None = None
    url = _postgres_url(args.database_url) if args.database_url else ""
    if not url:
        import pgserver

        temp_root = Path(tempfile.mkdtemp(prefix="birge-match-bench-pg-"))
        pg = pgserver.get_server(temp_root / "data", cleanup_mode="delete")
        url = _postgres_url(pg.get_uri())
        print(f"[matches] ephemeral PostgreSQL: {_safe_target(url)}")

    try:
        return _run(args, url)
    finally:
        if pg is not None:
            pg.cleanup()
        if temp_root is not None:
            shutil.rmtree(temp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
