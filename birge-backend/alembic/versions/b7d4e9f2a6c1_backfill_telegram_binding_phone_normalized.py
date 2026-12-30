"""Backfill telegram_bindings.phone_normalized with canonical digits

Revision ID: b7d4e9f2a6c1
Revises: c4e8a1b2d3f4
Create Date: 2026-12-30
"""
from typing import Optional, Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7d4e9f2a6c1"
down_revision: Union[str, None] = "c4e8a1b2d3f4"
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


def _backfill_telegram_bindings(conn) -> None:
    bindings = sa.table(
        "telegram_bindings",
        sa.column("id", sa.Integer),
        sa.column("phone", sa.String),
        sa.column("phone_normalized", sa.String),
    )
    rows = conn.execute(
        sa.select(
            bindings.c.id,
            bindings.c.phone,
            bindings.c.phone_normalized,
        )
    ).all()
    for binding_id, phone, phone_normalized in rows:
        normalized = (
            _normalize_phone_digits(phone_normalized)
            or _normalize_phone_digits(phone)
        )
        if normalized is not None and normalized != phone_normalized:
            conn.execute(
                bindings.update()
                .where(bindings.c.id == binding_id)
                .values(phone_normalized=normalized)
            )


def upgrade() -> None:
    _backfill_telegram_bindings(op.get_bind())


def downgrade() -> None:
    # Data-only backfill; original legacy values are not recoverable.
    pass
