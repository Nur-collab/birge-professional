"""Add index on audit_logs.created_at for retention batch deletes

Revision ID: e8f1a2b3c4d5
Revises: d5f7b9c1e3a2
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op


revision: str = "e8f1a2b3c4d5"
down_revision: Union[str, None] = "d5f7b9c1e3a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
