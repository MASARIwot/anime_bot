"""Remember bot messages that deletion may remove from Telegram.

Revision ID: 0002_deletable_messages
Revises: 0001_initial_schema
Create Date: 2026-12-11

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_deletable_messages"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "deletable_messages",
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("chat_id", "message_id"),
    )
    op.create_index("ix_deletable_messages_user", "deletable_messages", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_deletable_messages_user", table_name="deletable_messages")
    op.drop_table("deletable_messages")
