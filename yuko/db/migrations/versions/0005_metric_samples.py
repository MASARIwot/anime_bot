"""Operator latency samples with minute/hour rollups for /stats.

Raw samples stay short-lived; minute and hour buckets keep useful history
bounded by age TTL (not a crude max-row-only policy).

Revision ID: 0005_metric_samples
Revises: 0004_gap_signals
Create Date: 2026-12-21

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_metric_samples"
down_revision: Union[str, None] = "0004_gap_signals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "metric_samples",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("duration_ms", sa.Float(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_metric_samples_name_created",
        "metric_samples",
        ["name", "created_at"],
    )
    op.create_index(
        "ix_metric_samples_created",
        "metric_samples",
        ["created_at"],
    )

    # 1-minute buckets: recent history with real percentiles from raw fold.
    op.create_table(
        "metric_minute",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("bucket", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("errors", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("sum_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("min_ms", sa.Float(), nullable=True),
        sa.Column("max_ms", sa.Float(), nullable=True),
        sa.Column("p50_ms", sa.Float(), nullable=True),
        sa.Column("p95_ms", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("name", "bucket", name="pk_metric_minute"),
    )
    op.create_index("ix_metric_minute_bucket", "metric_minute", ["bucket"])

    # Hourly buckets: longer history; percentiles are fold-time snapshots.
    op.create_table(
        "metric_hourly",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("errors", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("sum_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("min_ms", sa.Float(), nullable=True),
        sa.Column("max_ms", sa.Float(), nullable=True),
        sa.Column("p50_ms", sa.Float(), nullable=True),
        sa.Column("p95_ms", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("name", "hour", name="pk_metric_hourly"),
    )
    op.create_index("ix_metric_hourly_hour", "metric_hourly", ["hour"])


def downgrade() -> None:
    op.drop_index("ix_metric_hourly_hour", table_name="metric_hourly")
    op.drop_table("metric_hourly")
    op.drop_index("ix_metric_minute_bucket", table_name="metric_minute")
    op.drop_table("metric_minute")
    op.drop_index("ix_metric_samples_created", table_name="metric_samples")
    op.drop_index("ix_metric_samples_name_created", table_name="metric_samples")
    op.drop_table("metric_samples")
