"""Persist that a work-item due reminder was already sent.

Revision ID: 0010_work_item_due_reminder
Revises: 0009_work_item_due
Create Date: 2026-12-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_work_item_due_reminder"
down_revision: Union[str, None] = "0009_work_item_due"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "work_items",
        sa.Column("due_reminded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_work_items_due_reminder",
        "work_items",
        ["due_at"],
        postgresql_where=sa.text(
            "due_at IS NOT NULL AND due_reminded_at IS NULL "
            "AND status IN ('open', 'doing', 'blocked')"
        ),
    )


def downgrade() -> None:
    op.drop_index("ix_work_items_due_reminder", table_name="work_items")
    op.drop_column("work_items", "due_reminded_at")
