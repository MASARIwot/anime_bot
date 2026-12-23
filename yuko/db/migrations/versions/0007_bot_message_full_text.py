"""Mark bot_messages whose snippet is the whole message (a dealt tarot spread).

Revision ID: 0007_bot_message_full_text
Revises: 0006_open_chat_summaries
Create Date: 2026-12-23

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_bot_message_full_text"
down_revision: Union[str, None] = "0006_open_chat_summaries"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "bot_messages",
        sa.Column("full_text", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    # Plain snippets are capped at 200 characters, so a longer spread lead was
    # stored from the spread's whole history text.
    op.execute(
        """
        UPDATE bot_messages SET full_text = true
        WHERE char_length(snippet) > 200
          AND (snippet LIKE 'Розклад таро%' OR snippet LIKE 'Tarot spread%'
               OR snippet LIKE 'Карта дня%' OR snippet LIKE 'Card of the day%')
        """
    )


def downgrade() -> None:
    op.drop_column("bot_messages", "full_text")
