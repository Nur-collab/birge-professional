"""add retryable reminder claim to trips

Revision ID: a4c8e1f7b2d9
Revises: e2c4a7d9b1f0
Create Date: 2026-12-03

A reminder is now claimed with a UTC timestamp before Telegram delivery. If the
web worker dies during delivery, another worker can reclaim it after the TTL
instead of losing the reminder because reminder_sent was written too early.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a4c8e1f7b2d9"
down_revision: Union[str, None] = "e2c4a7d9b1f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "trips",
        sa.Column("reminder_claimed_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("trips", "reminder_claimed_at")
