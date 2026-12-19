"""Store repeated product-gap signals for feedback-chat notes.

Revision ID: 0004_gap_signals
Revises: 0003_import_ledger
Create Date: 2026-12-19

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_gap_signals"
down_revision: Union[str, None] = "0003_import_ledger"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gap_signals",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_gap_signals_kind_created", "gap_signals", ["kind", "created_at"])
    op.create_index("ix_gap_signals_user", "gap_signals", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_gap_signals_user", table_name="gap_signals")
    op.drop_index("ix_gap_signals_kind_created", table_name="gap_signals")
    op.drop_table("gap_signals")
