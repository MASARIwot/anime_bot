"""Persist the Telegraph account and documentation page paths.

Revision ID: 0011_telegraph_docs
Revises: 0010_work_item_due_reminder
Create Date: 2026-12-27

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011_telegraph_docs"
down_revision: Union[str, None] = "0010_work_item_due_reminder"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "telegraph_account",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("access_token", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("id = 1", name="ck_telegraph_account_singleton"),
    )
    op.create_table(
        "telegraph_pages",
        sa.Column("doc_id", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("page_index", sa.Integer(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("doc_id", "language", "page_index"),
        sa.CheckConstraint("page_index >= 0", name="ck_telegraph_pages_index"),
    )


def downgrade() -> None:
    op.drop_table("telegraph_pages")
    op.drop_table("telegraph_account")
