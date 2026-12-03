"""add per-recipient reminder delivery tracking to trips

Revision ID: c9e3b7f1a2d4
Revises: a4c8e1f7b2d9
Create Date: 2026-12-03

A partial Telegram failure releases the reminder claim for a retry. This JSON
list records recipients that already received the message, so the retry only
notifies the remaining people instead of sending everything again.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9e3b7f1a2d4"
down_revision: Union[str, None] = "a4c8e1f7b2d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "trips",
        sa.Column("reminder_delivered_to", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("trips", "reminder_delivered_to")
