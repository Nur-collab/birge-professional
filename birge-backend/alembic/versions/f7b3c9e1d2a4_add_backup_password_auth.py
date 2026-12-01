"""Add optional backup password hash for Level 2 login without Telegram.

Revision ID: f7b3c9e1d2a4
Revises: e6a2b4d8c1f3
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa


revision = "f7b3c9e1d2a4"
down_revision = "e6a2b4d8c1f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("password_hash", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("password_hash")
