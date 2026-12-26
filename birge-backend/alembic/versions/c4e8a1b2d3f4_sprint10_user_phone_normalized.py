"""Sprint 10 add users.phone_normalized for indexed phone lookup

Revision ID: c4e8a1b2d3f4
Revises: a7c9e1f3b5d2
Create Date: 2026-12-26
"""
from typing import Optional, Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4e8a1b2d3f4"
down_revision: Union[str, None] = "a7c9e1f3b5d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _normalize_phone_digits(raw_phone: Optional[str]) -> Optional[str]:
    if not raw_phone:
        return None
    text_val = str(raw_phone).strip()
    if not text_val or text_val.startswith("deleted_"):
        return None
    digits = "".join(ch for ch in text_val if ch.isdigit())
    if not digits:
        return None
    if len(digits) == 10 and digits.startswith("0"):
        digits = "996" + digits[1:]
    elif len(digits) == 9:
        digits = "996" + digits
    return digits[:32]


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("phone_normalized", sa.String(length=32), nullable=True),
    )
    conn = op.get_bind()
    users_table = sa.table(
        "users",
        sa.column("id", sa.Integer),
        sa.column("phone", sa.String),
        sa.column("phone_normalized", sa.String),
    )
    rows = conn.execute(
        sa.select(users_table.c.id, users_table.c.phone).where(
            users_table.c.phone.isnot(None)
        )
    ).all()
    for user_id, phone in rows:
        normalized = _normalize_phone_digits(phone)
        if normalized is not None:
            conn.execute(
                users_table.update()
                .where(users_table.c.id == user_id)
                .values(phone_normalized=normalized)
            )
    op.create_index(
        "ix_users_phone_normalized",
        "users",
        ["phone_normalized"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_users_phone_normalized", table_name="users")
    op.drop_column("users", "phone_normalized")
