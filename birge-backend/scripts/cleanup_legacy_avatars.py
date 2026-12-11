"""Report legacy avatar URLs that contain a phone number.

Dry-run is the default: the script only reads the users table and prints
masked examples. To update rows, pass both --apply and --confirm.

Usage (from birge-backend):
    python scripts/cleanup_legacy_avatars.py --database-url "$DATABASE_URL"
    python scripts/cleanup_legacy_avatars.py --database-url "$DATABASE_URL" \
        --apply --confirm
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterable

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import make_url

LEGACY_PREFIX = "https://i.pravatar.cc/150?u="
LEGACY_PATTERN = f"{LEGACY_PREFIX}%"
REPLACEMENT = "https://i.pravatar.cc/150"
CHUNK_SIZE = 500


def _mask_photo(photo: str) -> str:
    """Keep the URL shape but hide the query value."""
    head, separator, _ = photo.partition("?u=")
    return f"{head}?u=***" if separator else photo


def _legacy_phone_photos(rows: Iterable[tuple[int, str | None]]) -> list[tuple[int, str]]:
    """Return rows whose query value is all digits, as the old code wrote it."""
    matched: list[tuple[int, str]] = []
    for user_id, photo in rows:
        if not photo or not photo.startswith(LEGACY_PREFIX):
            continue
        if photo[len(LEGACY_PREFIX) :].isdigit():
            matched.append((user_id, photo))
    return matched


def _normalize_database_url(database_url: str) -> str:
    """Select the installed psycopg2 driver, as database.py does."""
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg2://" + database_url[len("postgres://") :]
    if database_url.startswith("postgresql://") and not database_url.startswith(
        "postgresql+"
    ):
        return "postgresql+psycopg2://" + database_url[len("postgresql://") :]
    return database_url


def _target_label(database_url: str) -> str:
    """Show the target without credentials."""
    parsed = make_url(database_url)
    database = parsed.database or ""
    if parsed.host:
        return f"{parsed.drivername}://{parsed.host}/{database}"
    return f"{parsed.drivername}://{database}"


def _chunks(values: list[int], size: int) -> Iterable[list[int]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Find and optionally replace avatar URLs that embed a phone number."
    )
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        help="SQLAlchemy database URL (default: DATABASE_URL).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum masked examples to print (default: 20).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the neutral avatar URL. Requires --confirm.",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm the write. Without it --apply exits without changes.",
    )
    args = parser.parse_args()

    if not args.database_url:
        print("DATABASE_URL is not set; pass --database-url.", file=sys.stderr)
        return 2
    args.database_url = _normalize_database_url(args.database_url)
    if args.limit < 0:
        print("--limit must be zero or greater.", file=sys.stderr)
        return 2
    if args.apply and not args.confirm:
        print("Refusing to write without --confirm. No changes made.", file=sys.stderr)
        return 2

    engine = create_engine(args.database_url, pool_pre_ping=True)
    print(f"Target: {_target_label(args.database_url)}")

    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT id, photo FROM users WHERE photo LIKE :pattern ORDER BY id"),
            {"pattern": LEGACY_PATTERN},
        ).all()
        matched = _legacy_phone_photos(rows)

    print(f"Matched legacy phone avatars: {len(matched)}")
    for user_id, photo in matched[: args.limit]:
        print(f"  user_id={user_id} photo={_mask_photo(photo)}")
    if len(matched) > args.limit:
        print(f"  ... {len(matched) - args.limit} more")

    if not args.apply:
        print("Dry-run only. No changes made.")
        return 0
    if not matched:
        print("Nothing to update.")
        return 0

    updated = 0
    with engine.begin() as connection:
        update_statement = text(
            "UPDATE users SET photo = :replacement "
            "WHERE id IN :ids AND photo LIKE :pattern"
        ).bindparams(bindparam("ids", expanding=True))
        for chunk in _chunks([user_id for user_id, _ in matched], CHUNK_SIZE):
            result = connection.execute(
                update_statement,
                {"replacement": REPLACEMENT, "ids": chunk, "pattern": LEGACY_PATTERN},
            )
            updated += result.rowcount or 0

    print(f"Updated rows: {updated}")
    return 0 if updated == len(matched) else 1


if __name__ == "__main__":
    raise SystemExit(main())
