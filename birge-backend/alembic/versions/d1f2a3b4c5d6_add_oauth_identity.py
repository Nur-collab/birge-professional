"""add OAuth identities and verified email

Revision ID: d1f2a3b4c5d6
Revises: b8d4e2f6a1c3
Create Date: 2026-12-02

Google / Apple identities live in their own table keyed by the provider's
stable ``sub`` claim, so one account can link both providers and two concurrent
first logins cannot create duplicate accounts. ``users.email`` stores the
provider-verified email and is the linking key to an existing phone account.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "d1f2a3b4c5d6"
down_revision: Union[str, None] = "b8d4e2f6a1c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email", sa.String(length=255), nullable=True))
    op.create_index("uq_users_email", "users", ["email"], unique=True)

    op.create_table(
        "oauth_identities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "uq_oauth_identities_provider_subject",
        "oauth_identities",
        ["provider", "subject"],
        unique=True,
    )
    op.create_index(
        "uq_oauth_identities_user_provider",
        "oauth_identities",
        ["user_id", "provider"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_oauth_identities_user_provider", table_name="oauth_identities")
    op.drop_index("uq_oauth_identities_provider_subject", table_name="oauth_identities")
    op.drop_table("oauth_identities")
    op.drop_index("uq_users_email", table_name="users")
    op.drop_column("users", "email")
