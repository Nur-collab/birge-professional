"""Sprint 7 indexes, redundant index cleanup, and unique open abuse reports

Revision ID: f1a2b3c4d5e6
Revises: e9c1a4f7b2d8
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, None] = "e9c1a4f7b2d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _dedupe_open_abuse_reports(connection) -> None:
    """Keep the newest open report per reporter/target/(trip_id or NULL)."""
    rows = connection.execute(
        sa.text(
            "SELECT id, reporter_id, target_user_id, trip_id FROM abuse_reports "
            "WHERE status = 'open' AND reporter_id IS NOT NULL ORDER BY id DESC"
        )
    ).fetchall()
    seen: set[tuple[int, int, int | None]] = set()
    duplicate_ids: list[int] = []
    for report_id, reporter_id, target_user_id, trip_id in rows:
        key = (reporter_id, target_user_id, trip_id)
        if key in seen:
            duplicate_ids.append(report_id)
        else:
            seen.add(key)
    for report_id in duplicate_ids:
        connection.execute(
            sa.text(
                "UPDATE abuse_reports "
                "SET status = 'dismissed', "
                "admin_note = COALESCE(admin_note, 'Deduplicated by migration f1a2b3c4d5e6') "
                "WHERE id = :report_id"
            ),
            {"report_id": report_id},
        )


def upgrade() -> None:
    _dedupe_open_abuse_reports(op.get_bind())

    # Add missing query/FK/cleanup indexes.
    op.create_index("ix_reviews_user_id_id", "reviews", ["user_id", "id"], unique=False)
    op.create_index(
        "ix_audit_logs_action_created",
        "audit_logs",
        ["action", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_refresh_sessions_expires_at",
        "refresh_sessions",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_login_codes_expires_used",
        "login_codes",
        ["expires_at", "used_at"],
        unique=False,
    )
    op.create_index(
        "ix_tg_auth_challenges_expires_consumed",
        "telegram_auth_challenges",
        ["expires_at", "consumed_at"],
        unique=False,
    )
    op.create_index(
        "ix_telegram_auth_challenges_phone_e164",
        "telegram_auth_challenges",
        ["phone_e164"],
        unique=False,
    )
    op.create_index(
        "ix_telegram_auth_challenges_phone_formatted",
        "telegram_auth_challenges",
        ["phone_formatted"],
        unique=False,
    )
    op.create_index(
        "ix_abuse_reports_reviewed_by",
        "abuse_reports",
        ["reviewed_by"],
        unique=False,
    )
    op.create_index(
        "ix_trip_inquiries_sender_id",
        "trip_inquiries",
        ["sender_id"],
        unique=False,
    )

    # Partial unique indexes prevent duplicate open reports from TOCTOU races.
    op.create_index(
        "uq_abuse_reports_open_trip",
        "abuse_reports",
        ["reporter_id", "target_user_id", "trip_id"],
        unique=True,
        sqlite_where=sa.text("status = 'open' AND trip_id IS NOT NULL"),
        postgresql_where=sa.text("status = 'open' AND trip_id IS NOT NULL"),
    )
    op.create_index(
        "uq_abuse_reports_open_general",
        "abuse_reports",
        ["reporter_id", "target_user_id"],
        unique=True,
        sqlite_where=sa.text("status = 'open' AND trip_id IS NULL"),
        postgresql_where=sa.text("status = 'open' AND trip_id IS NULL"),
    )

    # Drop redundant single-column left-prefix indexes covered by composites.
    op.drop_index("ix_refresh_sessions_user_id", table_name="refresh_sessions")
    op.drop_index(
        "ix_telegram_auth_challenges_chat_id",
        table_name="telegram_auth_challenges",
    )
    op.drop_index("ix_funnel_events_day", table_name="funnel_events")
    op.drop_index("ix_trip_inquiries_trip_id", table_name="trip_inquiries")


def downgrade() -> None:
    op.create_index("ix_trip_inquiries_trip_id", "trip_inquiries", ["trip_id"], unique=False)
    op.create_index("ix_funnel_events_day", "funnel_events", ["day"], unique=False)
    op.create_index(
        "ix_telegram_auth_challenges_chat_id",
        "telegram_auth_challenges",
        ["chat_id"],
        unique=False,
    )
    op.create_index("ix_refresh_sessions_user_id", "refresh_sessions", ["user_id"], unique=False)

    op.drop_index("uq_abuse_reports_open_general", table_name="abuse_reports")
    op.drop_index("uq_abuse_reports_open_trip", table_name="abuse_reports")
    op.drop_index("ix_trip_inquiries_sender_id", table_name="trip_inquiries")
    op.drop_index("ix_abuse_reports_reviewed_by", table_name="abuse_reports")
    op.drop_index(
        "ix_telegram_auth_challenges_phone_formatted",
        table_name="telegram_auth_challenges",
    )
    op.drop_index(
        "ix_telegram_auth_challenges_phone_e164",
        table_name="telegram_auth_challenges",
    )
    op.drop_index(
        "ix_tg_auth_challenges_expires_consumed",
        table_name="telegram_auth_challenges",
    )
    op.drop_index("ix_login_codes_expires_used", table_name="login_codes")
    op.drop_index("ix_refresh_sessions_expires_at", table_name="refresh_sessions")
    op.drop_index("ix_audit_logs_action_created", table_name="audit_logs")
    op.drop_index("ix_reviews_user_id_id", table_name="reviews")
