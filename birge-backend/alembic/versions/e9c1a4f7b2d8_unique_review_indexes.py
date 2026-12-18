"""prevent duplicate active and legacy reviews

Revision ID: e9c1a4f7b2d8
Revises: d4a7e1f9b2c3
Create Date: 2026-12-17

Duplicate rows written before the partial unique indexes existed are collapsed
to the oldest review per author/target/trip, or per author/target when trip_id
is NULL. Anonymized rows have author_id NULL and are intentionally excluded so
account deletion never collides. Rows with NULL user_id are skipped because SQL
unique indexes treat NULL keys as distinct.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e9c1a4f7b2d8"
down_revision: Union[str, None] = "d4a7e1f9b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _dedupe_reviews(connection) -> None:
    rows = connection.execute(
        sa.text(
            "SELECT id, user_id, author_id, trip_id FROM reviews "
            "WHERE author_id IS NOT NULL AND user_id IS NOT NULL ORDER BY id"
        )
    ).fetchall()
    seen: set[tuple[int, int, int | None]] = set()
    duplicate_ids: list[int] = []
    affected_users: set[int] = set()
    for review_id, user_id, author_id, trip_id in rows:
        key = (user_id, author_id, trip_id)
        if key in seen:
            duplicate_ids.append(review_id)
            if user_id is not None:
                affected_users.add(user_id)
        else:
            seen.add(key)

    for review_id in duplicate_ids:
        connection.execute(
            sa.text("DELETE FROM reviews WHERE id = :review_id"),
            {"review_id": review_id},
        )
    for user_id in affected_users:
        total, count = connection.execute(
            sa.text(
                "SELECT COALESCE(SUM(rating), 0), COUNT(rating) FROM reviews "
                "WHERE user_id = :user_id AND rating IS NOT NULL"
            ),
            {"user_id": user_id},
        ).one()
        rating = int(total * 10 / count) / 10.0 if count else 5.0
        connection.execute(
            sa.text(
                "UPDATE users SET trust_rating = :rating WHERE id = :user_id"
            ),
            {"rating": rating, "user_id": user_id},
        )


def upgrade() -> None:
    _dedupe_reviews(op.get_bind())
    op.create_index(
        "uq_reviews_user_author_trip",
        "reviews",
        ["user_id", "author_id", "trip_id"],
        unique=True,
        sqlite_where=sa.text("author_id IS NOT NULL AND trip_id IS NOT NULL"),
        postgresql_where=sa.text("author_id IS NOT NULL AND trip_id IS NOT NULL"),
    )
    op.create_index(
        "uq_reviews_user_author_legacy",
        "reviews",
        ["user_id", "author_id"],
        unique=True,
        sqlite_where=sa.text("author_id IS NOT NULL AND trip_id IS NULL"),
        postgresql_where=sa.text("author_id IS NOT NULL AND trip_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_reviews_user_author_legacy", table_name="reviews")
    op.drop_index("uq_reviews_user_author_trip", table_name="reviews")
