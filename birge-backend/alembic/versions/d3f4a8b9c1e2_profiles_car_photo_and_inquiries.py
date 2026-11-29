"""Add car_photo, bio, optional social contacts, and pre-request trip inquiries

Revision ID: d3f4a8b9c1e2
Revises: c2d5e8f1a3b4
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa


revision = "d3f4a8b9c1e2"
down_revision = "c2d5e8f1a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("car_photo", sa.String(), nullable=True))
    op.add_column("users", sa.Column("bio", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("whatsapp_phone", sa.String(length=32), nullable=True))
    op.add_column("users", sa.Column("telegram_username", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("instagram_handle", sa.String(length=64), nullable=True))
    op.add_column(
        "users",
        sa.Column(
            "show_socials_in_profile",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    op.create_table(
        "trip_inquiries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("trip_id", sa.Integer(), nullable=False),
        sa.Column("asker_id", sa.Integer(), nullable=False),
        sa.Column("sender_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["asker_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sender_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trip_id"], ["trips.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trip_inquiries_id", "trip_inquiries", ["id"])
    op.create_index("ix_trip_inquiries_trip_id", "trip_inquiries", ["trip_id"])
    op.create_index("ix_trip_inquiries_asker_id", "trip_inquiries", ["asker_id"])
    op.create_index(
        "ix_trip_inquiries_trip_asker_id",
        "trip_inquiries",
        ["trip_id", "asker_id", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_trip_inquiries_trip_asker_id", table_name="trip_inquiries")
    op.drop_index("ix_trip_inquiries_asker_id", table_name="trip_inquiries")
    op.drop_index("ix_trip_inquiries_trip_id", table_name="trip_inquiries")
    op.drop_index("ix_trip_inquiries_id", table_name="trip_inquiries")
    op.drop_table("trip_inquiries")

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("show_socials_in_profile")
        batch_op.drop_column("instagram_handle")
        batch_op.drop_column("telegram_username")
        batch_op.drop_column("whatsapp_phone")
        batch_op.drop_column("bio")
        batch_op.drop_column("car_photo")
