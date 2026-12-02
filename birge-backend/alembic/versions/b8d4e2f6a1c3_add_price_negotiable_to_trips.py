"""add price_negotiable to trips

Revision ID: b8d4e2f6a1c3
Revises: f7b3c9e1d2a4
Create Date: 2026-12-02

A passenger and a driver can now agree on the price in chat instead of a fixed
per-seat amount.  price_per_seat stays 0 for such trips so "negotiable" is
never confused with "free".
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "b8d4e2f6a1c3"
down_revision: Union[str, None] = "f7b3c9e1d2a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "trips",
        sa.Column(
            "price_negotiable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("trips", "price_negotiable")
