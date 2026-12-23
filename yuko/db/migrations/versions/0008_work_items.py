"""Chat work items: shared todos with assignee, status, blocker, and one dependency.

Revision ID: 0008_work_items
Revises: 0007_bot_message_full_text
Create Date: 2026-12-23

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_work_items"
down_revision: Union[str, None] = "0007_bot_message_full_text"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "work_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("thread_id", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column("visibility", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("assignee_user_id", sa.BigInteger(), nullable=True),
        sa.Column("progress_note", sa.Text(), nullable=True),
        sa.Column("blocker_note", sa.Text(), nullable=True),
        sa.Column(
            "depends_on_id",
            sa.BigInteger(),
            sa.ForeignKey("work_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("visibility IN ('private', 'chat')", name="ck_work_items_visibility"),
        sa.CheckConstraint(
            "status IN ('open', 'doing', 'blocked', 'done', 'cancelled')",
            name="ck_work_items_status",
        ),
        sa.CheckConstraint("depends_on_id IS NULL OR depends_on_id <> id", name="ck_work_items_not_self"),
    )
    op.create_index("ix_work_items_chat_thread", "work_items", ["chat_id", "thread_id", "status"])
    op.create_index("ix_work_items_created_by", "work_items", ["created_by"])
    op.create_index("ix_work_items_assignee", "work_items", ["assignee_user_id"])
    op.create_index("ix_work_items_depends_on", "work_items", ["depends_on_id"])


def downgrade() -> None:
    op.drop_index("ix_work_items_depends_on", table_name="work_items")
    op.drop_index("ix_work_items_assignee", table_name="work_items")
    op.drop_index("ix_work_items_created_by", table_name="work_items")
    op.drop_index("ix_work_items_chat_thread", table_name="work_items")
    op.drop_table("work_items")
