"""Optional due date on a chat work item.

Revision ID: 0009_work_item_due
Revises: 0008_work_items
Create Date: 2026-12-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_work_item_due"
down_revision: Union[str, None] = "0008_work_items"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "work_items",
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "work_items",
        sa.Column(
            "due_has_time",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("work_items", "due_has_time")
    op.drop_column("work_items", "due_at")
