#!/usr/bin/env python3
"""Batch re-encrypt EncryptedString columns onto the active PII_ENCRYPTION_KEY.

Reads raw stored strings directly via SQLAlchemy Core (bypassing ORM TypeDecorator)
so legacy plaintext rows and ciphertexts encrypted under PII_ENCRYPTION_FALLBACK_KEYS
are accurately detected and re-encrypted under the primary key.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import database  # noqa: E402
import models  # noqa: E402
from pii_crypto import reencrypt_to_primary  # noqa: E402

_ENCRYPTED_COLUMNS = tuple(
    col.name
    for col in models.User.__table__.columns
    if isinstance(col.type, models.EncryptedString)
)
_USERS_RAW = sa.table(
    models.User.__tablename__,
    sa.column("id", sa.Integer),
    *(sa.column(name, sa.String) for name in _ENCRYPTED_COLUMNS),
)


def rotate_user_payment_pii(
    db: Session,
    *,
    dry_run: bool = True,
    batch_size: int = 100,
) -> dict[str, int]:
    """Scan users in keyset batches and re-encrypt outdated PII columns using CAS predicates."""
    stats = {"scanned": 0, "users_updated": 0, "fields_updated": 0, "conflicts": 0}
    if not _ENCRYPTED_COLUMNS:
        return stats

    last_id = 0
    step = max(1, int(batch_size))

    while True:
        rows = (
            db.execute(
                sa.select(
                    _USERS_RAW.c.id,
                    *(_USERS_RAW.c[name] for name in _ENCRYPTED_COLUMNS),
                )
                .where(_USERS_RAW.c.id > last_id)
                .order_by(_USERS_RAW.c.id.asc())
                .limit(step)
            )
            .mappings()
            .all()
        )
        if not rows:
            break

        batch_changed = False
        for row in rows:
            stats["scanned"] += 1
            last_id = row["id"]
            updates: dict[str, object] = {}
            cas_predicates = [_USERS_RAW.c.id == row["id"]]
            for col in _ENCRYPTED_COLUMNS:
                old_val = row[col]
                new_val, changed = reencrypt_to_primary(old_val)
                if changed:
                    updates[col] = new_val
                    cas_predicates.append(
                        _USERS_RAW.c[col].is_(None)
                        if old_val is None
                        else _USERS_RAW.c[col] == old_val
                    )
            if updates:
                if dry_run:
                    stats["users_updated"] += 1
                    stats["fields_updated"] += len(updates)
                else:
                    result = db.execute(
                        sa.update(_USERS_RAW)
                        .where(*cas_predicates)
                        .values(**updates)
                    )
                    if result.rowcount == 1:
                        stats["users_updated"] += 1
                        stats["fields_updated"] += len(updates)
                        batch_changed = True
                    else:
                        # Row changed concurrently (e.g. PATCH /users/me); skip rather than clobbering.
                        stats["conflicts"] += 1

        if batch_changed and not dry_run:
            try:
                db.commit()
            except Exception:
                db.rollback()
                raise

    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rotate User payment PII encryption keys.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write re-encrypted ciphertexts to the database (default is dry-run).",
    )
    parser.add_argument("--batch-size", type=int, default=100, help="Rows per commit batch.")
    args = parser.parse_args(argv)

    with database.SessionLocal() as db:
        stats = rotate_user_payment_pii(db, dry_run=not args.apply, batch_size=args.batch_size)
    mode = "apply" if args.apply else "dry-run"
    print(f"PII key rotation ({mode}): {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
