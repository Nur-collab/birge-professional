"""make sms_codes.phone unique

Revision ID: e2c4a7d9b1f0
Revises: d1f2a3b4c5d6
Create Date: 2026-12-03

The OTP flow used select-then-insert, so two concurrent sends could create
duplicate rows for one phone and make ``verify_sms_code`` non-deterministic.
Keep the newest row per phone and enforce one row at the database level.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e2c4a7d9b1f0"
down_revision: Union[str, None] = "d1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(sa.text(
        """
        SELECT phone, MAX(id) AS keep_id
        FROM sms_codes
        WHERE phone IS NOT NULL
        GROUP BY phone
        HAVING COUNT(*) > 1
        """
    )).fetchall()
    for phone, keep_id in duplicates:
        bind.execute(
            sa.text(
                "DELETE FROM sms_codes WHERE phone = :phone AND id != :keep_id"
            ),
            {"phone": phone, "keep_id": keep_id},
        )

    op.drop_index("ix_sms_codes_phone", table_name="sms_codes")
    op.create_index("ix_sms_codes_phone", "sms_codes", ["phone"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_sms_codes_phone", table_name="sms_codes")
    op.create_index("ix_sms_codes_phone", "sms_codes", ["phone"], unique=False)
