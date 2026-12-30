"""Sprint 11 partial unique phone_normalized and 1000-DAU partial indexes

Revision ID: d5f7b9c1e3a2
Revises: b7d4e9f2a6c1
Create Date: 2026-12-30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d5f7b9c1e3a2"
down_revision: Union[str, None] = "b7d4e9f2a6c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    dups = conn.execute(
        sa.text(
            "SELECT phone_normalized, COUNT(*) AS cnt FROM users "
            "WHERE phone_normalized IS NOT NULL "
            "GROUP BY phone_normalized HAVING COUNT(*) > 1"
        )
    ).all()
    if dups:
        details = ", ".join(f"{row[0]} (x{row[1]})" for row in dups[:10])
        raise RuntimeError(
            "Cannot create unique index uq_users_phone_normalized; duplicate rows found: "
            + details
        )

    op.drop_index("ix_users_phone_normalized", table_name="users")
    op.create_index(
        "uq_users_phone_normalized",
        "users",
        ["phone_normalized"],
        unique=True,
        sqlite_where=sa.text("phone_normalized IS NOT NULL"),
        postgresql_where=sa.text("phone_normalized IS NOT NULL"),
    )
    op.create_index(
        "ix_trips_open_feed",
        "trips",
        ["role", "date", "time"],
        unique=False,
        sqlite_where=sa.text("status IN ('active', 'scheduled')"),
        postgresql_where=sa.text("status IN ('active', 'scheduled')"),
    )
    op.create_index(
        "ix_trips_reminder_pending",
        "trips",
        ["status", "date"],
        unique=False,
        sqlite_where=sa.text(
            "reminder_sent = false AND status IN ('active', 'scheduled', 'matched')"
        ),
        postgresql_where=sa.text(
            "reminder_sent = false AND status IN ('active', 'scheduled', 'matched')"
        ),
    )
    op.create_index("ix_sms_codes_expires_at", "sms_codes", ["expires_at"], unique=False)
    op.drop_index("ix_funnel_events_actor_hash", table_name="funnel_events")


def downgrade() -> None:
    op.create_index("ix_funnel_events_actor_hash", "funnel_events", ["actor_hash"], unique=False)
    op.drop_index("ix_sms_codes_expires_at", table_name="sms_codes")
    op.drop_index("ix_trips_reminder_pending", table_name="trips")
    op.drop_index("ix_trips_open_feed", table_name="trips")
    op.drop_index("uq_users_phone_normalized", table_name="users")
    op.create_index(
        "ix_users_phone_normalized",
        "users",
        ["phone_normalized"],
        unique=False,
    )
