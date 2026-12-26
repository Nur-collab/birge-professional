"""Sprint 9 composite index on trip_requests(requester_trip_id, status)

Revision ID: a7c9e1f3b5d2
Revises: f1a2b3c4d5e6
Create Date: 2026-12-26
"""
from typing import Sequence, Union

from alembic import op


revision: str = "a7c9e1f3b5d2"
down_revision: Union[str, None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_trip_requests_requester_trip_status",
        "trip_requests",
        ["requester_trip_id", "status"],
        unique=False,
    )
    op.drop_index("ix_trip_requests_requester_trip_id", table_name="trip_requests")


def downgrade() -> None:
    op.create_index(
        "ix_trip_requests_requester_trip_id",
        "trip_requests",
        ["requester_trip_id"],
        unique=False,
    )
    op.drop_index("ix_trip_requests_requester_trip_status", table_name="trip_requests")
