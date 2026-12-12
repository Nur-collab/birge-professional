"""add push_device_tokens table for native FCM/APNs notifications

Revision ID: d4a7e1f9b2c3
Revises: c8f2e4a1b9d0
Create Date: 2026-12-12
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4a7e1f9b2c3"
down_revision: Union[str, None] = "c8f2e4a1b9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "push_device_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_push_device_tokens_id", "push_device_tokens", ["id"], unique=False)
    op.create_index("ix_push_device_tokens_user_id", "push_device_tokens", ["user_id"], unique=False)
    op.create_index(
        "ix_push_device_tokens_token_hash",
        "push_device_tokens",
        ["token_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_push_device_tokens_token_hash", table_name="push_device_tokens")
    op.drop_index("ix_push_device_tokens_user_id", table_name="push_device_tokens")
    op.drop_index("ix_push_device_tokens_id", table_name="push_device_tokens")
    op.drop_table("push_device_tokens")
