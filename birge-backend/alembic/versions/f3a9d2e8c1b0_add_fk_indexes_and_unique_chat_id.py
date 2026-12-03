"""add missing foreign-key indexes and unique telegram chat_id

Revision ID: f3a9d2e8c1b0
Revises: c9e3b7f1a2d4
Create Date: 2026-12-04

Adds indexes for cascading deletes and user message lookups (reviews.trip_id,
chat_messages.sender_id, trip_requests.requester_trip_id) and deduplicates
telegram_bindings.chat_id before making its index unique.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f3a9d2e8c1b0"
down_revision: Union[str, None] = "c9e3b7f1a2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            """
            SELECT chat_id, MAX(id) AS keep_id
            FROM telegram_bindings
            WHERE chat_id IS NOT NULL
            GROUP BY chat_id
            HAVING COUNT(*) > 1
            """
        )
    ).fetchall()
    for chat_id, keep_id in duplicates:
        bind.execute(
            sa.text(
                "DELETE FROM telegram_bindings WHERE chat_id = :chat_id AND id != :keep_id"
            ),
            {"chat_id": chat_id, "keep_id": keep_id},
        )

    op.create_index("ix_reviews_trip_id", "reviews", ["trip_id"], unique=False)
    op.create_index("ix_chat_messages_sender_id", "chat_messages", ["sender_id"], unique=False)
    op.create_index(
        "ix_trip_requests_requester_trip_id",
        "trip_requests",
        ["requester_trip_id"],
        unique=False,
    )
    op.drop_index("ix_telegram_bindings_chat_id", table_name="telegram_bindings")
    op.create_index(
        "ix_telegram_bindings_chat_id",
        "telegram_bindings",
        ["chat_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_telegram_bindings_chat_id", table_name="telegram_bindings")
    op.create_index(
        "ix_telegram_bindings_chat_id",
        "telegram_bindings",
        ["chat_id"],
        unique=False,
    )
    op.drop_index("ix_trip_requests_requester_trip_id", table_name="trip_requests")
    op.drop_index("ix_chat_messages_sender_id", table_name="chat_messages")
    op.drop_index("ix_reviews_trip_id", table_name="reviews")
