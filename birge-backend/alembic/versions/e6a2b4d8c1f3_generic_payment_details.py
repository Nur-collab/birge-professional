"""Replace MBank/Elkart fields with generic bank and payment details

Revision ID: e6a2b4d8c1f3
Revises: d3f4a8b9c1e2
Create Date: 2026-11-30

Existing mbank_phone ciphertext is copied into payment_details and the bank is
set to MBank. elkart_number is dropped because card numbers are intentionally
not retained. A downgrade cannot restore dropped card numbers.
"""
from alembic import op
import sqlalchemy as sa


revision = "e6a2b4d8c1f3"
down_revision = "d3f4a8b9c1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("payment_bank", sa.String(length=80), nullable=True),
    )
    op.add_column("users", sa.Column("payment_details", sa.String(), nullable=True))
    op.execute(
        "UPDATE users SET payment_bank = 'MBank', payment_details = mbank_phone "
        "WHERE mbank_phone IS NOT NULL AND mbank_phone != ''"
    )
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("elkart_number")
        batch_op.drop_column("mbank_phone")


def downgrade() -> None:
    op.add_column("users", sa.Column("mbank_phone", sa.String(), nullable=True))
    op.add_column("users", sa.Column("elkart_number", sa.String(), nullable=True))
    op.execute(
        "UPDATE users SET mbank_phone = payment_details "
        "WHERE payment_bank = 'MBank' AND payment_details IS NOT NULL"
    )
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("payment_details")
        batch_op.drop_column("payment_bank")
