"""Allow a running chat_open summary while a group talk with Yuko is still live.

Revision ID: 0006_open_chat_summaries
Revises: 0005_metric_samples
Create Date: 2026-12-22

"""

from typing import Sequence, Union

from alembic import op

revision: str = "0006_open_chat_summaries"
down_revision: Union[str, None] = "0005_metric_samples"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_summaries_kind", "summaries", type_="check")
    op.create_check_constraint(
        "ck_summaries_kind",
        "summaries",
        "kind IN ('chat', 'user', 'chat_open')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM summaries WHERE kind = 'chat_open'")
    op.drop_constraint("ck_summaries_kind", "summaries", type_="check")
    op.create_check_constraint(
        "ck_summaries_kind",
        "summaries",
        "kind IN ('chat', 'user')",
    )
