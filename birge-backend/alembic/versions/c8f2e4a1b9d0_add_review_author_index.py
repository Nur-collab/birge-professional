"""add standalone index on reviews.author_id

Revision ID: c8f2e4a1b9d0
Revises: b8d4f0a2c7e1
Create Date: 2026-12-12

Speeds up author-scoped review anonymization and privacy export queries.
"""
from typing import Sequence, Union

from alembic import op


revision: str = "c8f2e4a1b9d0"
down_revision: Union[str, None] = "b8d4f0a2c7e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_reviews_author_id", "reviews", ["author_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_reviews_author_id", table_name="reviews")
