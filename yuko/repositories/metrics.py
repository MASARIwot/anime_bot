"""Persist samples and age-based minute/hour rollups for operator /stats."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.metrics import RAW_ROLLUP_SECONDS, MetricAggregate, MetricSample
from yuko.repositories._session import SessionOwner


class MetricsRepository(Protocol):
    async def insert_samples(self, samples: Sequence[MetricSample]) -> int: ...

    async def aggregate_window(self, *, hours: int = 24) -> list[MetricAggregate]: ...

    async def rollup_raw_to_minute(self, *, older_than_seconds: int = 90) -> int: ...

    async def rollup_minute_to_hour(self, *, keep_minute_hours: int = 48) -> int: ...

    async def delete_samples_older_than(self, *, hours: int) -> int: ...

    async def delete_minutes_older_than(self, *, hours: int) -> int: ...

    async def delete_hourly_older_than(self, *, days: int) -> int: ...

    async def cap_samples(self, *, max_rows: int) -> int: ...

    async def sample_count(self) -> int: ...


class PostgresMetricsRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def insert_samples(self, samples: Sequence[MetricSample]) -> int:
        if not samples:
            return 0
        rows = [
            {
                "name": sample.name[:120],
                "duration_ms": float(sample.duration_ms),
                "ok": bool(sample.ok),
            }
            for sample in samples
        ]
        stmt = text(
            """
            INSERT INTO metric_samples (name, duration_ms, ok)
            VALUES (:name, :duration_ms, :ok)
            """
        )
        async with self.session_scope() as session:
            for row in rows:
                await session.execute(stmt, row)
            return len(rows)

    async def aggregate_window(self, *, hours: int = 24) -> list[MetricAggregate]:
        """Read minute rollups + the still-raw tip (~RAW_ROLLUP_SECONDS) for /stats.

        Raw samples outside the tip window belong in ``metric_minute`` after rollup.
        Scanning the full hours window of ``metric_samples`` double-counts when
        rollup lags (or never ran) and is wasted work once the tip is rolled.
        """
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    WITH windowed AS (
                        SELECT
                            name,
                            count,
                            errors,
                            sum_ms,
                            min_ms,
                            max_ms,
                            p50_ms,
                            p95_ms
                        FROM metric_minute
                        WHERE bucket >= now() - CAST(:hours AS integer) * interval '1 hour'
                        UNION ALL
                        SELECT
                            name,
                            1::bigint AS count,
                            CASE WHEN NOT ok THEN 1 ELSE 0 END::bigint AS errors,
                            duration_ms AS sum_ms,
                            duration_ms AS min_ms,
                            duration_ms AS max_ms,
                            duration_ms AS p50_ms,
                            duration_ms AS p95_ms
                        FROM metric_samples
                        WHERE created_at >= now()
                            - CAST(:tip_seconds AS integer) * interval '1 second'
                    )
                    SELECT
                        name,
                        SUM(count)::bigint AS count,
                        SUM(errors)::bigint AS errors,
                        SUM(sum_ms) AS sum_ms,
                        MIN(min_ms) AS min_ms,
                        MAX(max_ms) AS max_ms,
                        CASE
                            WHEN SUM(count) > 0 THEN
                                SUM(COALESCE(p50_ms, 0) * count) / SUM(count)
                        END AS p50_ms,
                        CASE
                            WHEN SUM(count) > 0 THEN
                                SUM(COALESCE(p95_ms, 0) * count) / SUM(count)
                        END AS p95_ms
                    FROM windowed
                    GROUP BY name
                    ORDER BY name
                    """
                ),
                {"hours": int(hours), "tip_seconds": int(RAW_ROLLUP_SECONDS)},
            )
            return [_row_to_aggregate(row) for row in result.mappings()]

    async def rollup_raw_to_minute(self, *, older_than_seconds: int = 90) -> int:
        """Fold completed raw samples into minute buckets, then delete them.

        Idempotent: samples leave the table in the same statement as the upsert.
        """
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    WITH doomed AS (
                        DELETE FROM metric_samples
                        WHERE created_at < now() - CAST(:seconds AS integer) * interval '1 second'
                        RETURNING name, duration_ms, ok, created_at
                    ),
                    agg AS (
                        SELECT
                            name,
                            date_trunc('minute', created_at) AS bucket,
                            COUNT(*)::bigint AS count,
                            COUNT(*) FILTER (WHERE NOT ok)::bigint AS errors,
                            SUM(duration_ms) AS sum_ms,
                            MIN(duration_ms) AS min_ms,
                            MAX(duration_ms) AS max_ms,
                            percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
                            percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms
                        FROM doomed
                        GROUP BY name, date_trunc('minute', created_at)
                    ),
                    upserted AS (
                        INSERT INTO metric_minute (
                            name, bucket, count, errors, sum_ms, min_ms, max_ms, p50_ms, p95_ms
                        )
                        SELECT name, bucket, count, errors, sum_ms, min_ms, max_ms, p50_ms, p95_ms
                        FROM agg
                        ON CONFLICT (name, bucket) DO UPDATE SET
                            count = metric_minute.count + EXCLUDED.count,
                            errors = metric_minute.errors + EXCLUDED.errors,
                            sum_ms = metric_minute.sum_ms + EXCLUDED.sum_ms,
                            min_ms = LEAST(metric_minute.min_ms, EXCLUDED.min_ms),
                            max_ms = GREATEST(metric_minute.max_ms, EXCLUDED.max_ms),
                            p50_ms = CASE
                                WHEN metric_minute.count + EXCLUDED.count = 0 THEN NULL
                                ELSE (
                                    COALESCE(metric_minute.p50_ms, 0) * metric_minute.count
                                    + COALESCE(EXCLUDED.p50_ms, 0) * EXCLUDED.count
                                ) / (metric_minute.count + EXCLUDED.count)
                            END,
                            p95_ms = CASE
                                WHEN metric_minute.count + EXCLUDED.count = 0 THEN NULL
                                ELSE (
                                    COALESCE(metric_minute.p95_ms, 0) * metric_minute.count
                                    + COALESCE(EXCLUDED.p95_ms, 0) * EXCLUDED.count
                                ) / (metric_minute.count + EXCLUDED.count)
                            END
                        RETURNING 1
                    )
                    SELECT COUNT(*) FROM upserted
                    """
                ),
                {"seconds": int(older_than_seconds)},
            )
            return int(result.scalar() or 0)

    async def rollup_minute_to_hour(self, *, keep_minute_hours: int = 48) -> int:
        """Downsample minutes older than the keep window into hourly buckets."""
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    WITH doomed AS (
                        DELETE FROM metric_minute
                        WHERE bucket < now() - CAST(:keep_hours AS integer) * interval '1 hour'
                        RETURNING
                            name, bucket, count, errors, sum_ms, min_ms, max_ms, p50_ms, p95_ms
                    ),
                    agg AS (
                        SELECT
                            name,
                            date_trunc('hour', bucket) AS hour,
                            SUM(count)::bigint AS count,
                            SUM(errors)::bigint AS errors,
                            SUM(sum_ms) AS sum_ms,
                            MIN(min_ms) AS min_ms,
                            MAX(max_ms) AS max_ms,
                            CASE
                                WHEN SUM(count) > 0 THEN
                                    SUM(COALESCE(p50_ms, 0) * count) / SUM(count)
                            END AS p50_ms,
                            CASE
                                WHEN SUM(count) > 0 THEN
                                    SUM(COALESCE(p95_ms, 0) * count) / SUM(count)
                            END AS p95_ms
                        FROM doomed
                        GROUP BY name, date_trunc('hour', bucket)
                    ),
                    upserted AS (
                        INSERT INTO metric_hourly (
                            name, hour, count, errors, sum_ms, min_ms, max_ms, p50_ms, p95_ms
                        )
                        SELECT name, hour, count, errors, sum_ms, min_ms, max_ms, p50_ms, p95_ms
                        FROM agg
                        ON CONFLICT (name, hour) DO UPDATE SET
                            count = metric_hourly.count + EXCLUDED.count,
                            errors = metric_hourly.errors + EXCLUDED.errors,
                            sum_ms = metric_hourly.sum_ms + EXCLUDED.sum_ms,
                            min_ms = LEAST(metric_hourly.min_ms, EXCLUDED.min_ms),
                            max_ms = GREATEST(metric_hourly.max_ms, EXCLUDED.max_ms),
                            p50_ms = CASE
                                WHEN metric_hourly.count + EXCLUDED.count = 0 THEN NULL
                                ELSE (
                                    COALESCE(metric_hourly.p50_ms, 0) * metric_hourly.count
                                    + COALESCE(EXCLUDED.p50_ms, 0) * EXCLUDED.count
                                ) / (metric_hourly.count + EXCLUDED.count)
                            END,
                            p95_ms = CASE
                                WHEN metric_hourly.count + EXCLUDED.count = 0 THEN NULL
                                ELSE (
                                    COALESCE(metric_hourly.p95_ms, 0) * metric_hourly.count
                                    + COALESCE(EXCLUDED.p95_ms, 0) * EXCLUDED.count
                                ) / (metric_hourly.count + EXCLUDED.count)
                            END
                        RETURNING 1
                    )
                    SELECT COUNT(*) FROM upserted
                    """
                ),
                {"keep_hours": int(keep_minute_hours)},
            )
            return int(result.scalar() or 0)

    async def delete_samples_older_than(self, *, hours: int) -> int:
        """Safety TTL if rollup lagged; prefers rollup_raw_to_minute in normal path."""
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM metric_samples
                    WHERE created_at < now() - CAST(:hours AS integer) * interval '1 hour'
                    """
                ),
                {"hours": int(hours)},
            )
            return int(result.rowcount or 0)

    async def delete_minutes_older_than(self, *, hours: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM metric_minute
                    WHERE bucket < now() - CAST(:hours AS integer) * interval '1 hour'
                    """
                ),
                {"hours": int(hours)},
            )
            return int(result.rowcount or 0)

    async def delete_hourly_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM metric_hourly
                    WHERE hour < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": int(days)},
            )
            return int(result.rowcount or 0)

    async def cap_samples(self, *, max_rows: int) -> int:
        """Emergency backstop only — normal retention is age TTL + rollup."""
        if max_rows <= 0:
            return 0
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    WITH doomed AS (
                        SELECT id
                        FROM metric_samples
                        ORDER BY created_at DESC, id DESC
                        OFFSET :keep
                    )
                    DELETE FROM metric_samples
                    WHERE id IN (SELECT id FROM doomed)
                    """
                ),
                {"keep": int(max_rows)},
            )
            return int(result.rowcount or 0)

    async def sample_count(self) -> int:
        async with self.session_scope() as session:
            value = await session.scalar(text("SELECT COUNT(*) FROM metric_samples"))
            return int(value or 0)

    async def minute_count(self) -> int:
        async with self.session_scope() as session:
            value = await session.scalar(text("SELECT COUNT(*) FROM metric_minute"))
            return int(value or 0)

    async def hourly_count(self) -> int:
        async with self.session_scope() as session:
            value = await session.scalar(text("SELECT COUNT(*) FROM metric_hourly"))
            return int(value or 0)

    async def insert_sample_at(
        self,
        sample: MetricSample,
        *,
        created_at: datetime,
    ) -> None:
        """Test helper: insert one sample with a fixed timestamp."""
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO metric_samples (name, duration_ms, ok, created_at)
                    VALUES (:name, :duration_ms, :ok, :created_at)
                    """
                ),
                {
                    "name": sample.name[:120],
                    "duration_ms": float(sample.duration_ms),
                    "ok": bool(sample.ok),
                    "created_at": created_at,
                },
            )

    async def insert_minute_at(
        self,
        *,
        name: str,
        bucket: datetime,
        count: int,
        errors: int = 0,
        sum_ms: float = 0.0,
        min_ms: float | None = None,
        max_ms: float | None = None,
        p50_ms: float | None = None,
        p95_ms: float | None = None,
    ) -> None:
        """Test helper for minute buckets."""
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO metric_minute (
                        name, bucket, count, errors, sum_ms, min_ms, max_ms, p50_ms, p95_ms
                    )
                    VALUES (
                        :name, :bucket, :count, :errors, :sum_ms, :min_ms, :max_ms, :p50_ms, :p95_ms
                    )
                    ON CONFLICT (name, bucket) DO UPDATE SET
                        count = EXCLUDED.count,
                        errors = EXCLUDED.errors,
                        sum_ms = EXCLUDED.sum_ms,
                        min_ms = EXCLUDED.min_ms,
                        max_ms = EXCLUDED.max_ms,
                        p50_ms = EXCLUDED.p50_ms,
                        p95_ms = EXCLUDED.p95_ms
                    """
                ),
                {
                    "name": name[:120],
                    "bucket": bucket,
                    "count": int(count),
                    "errors": int(errors),
                    "sum_ms": float(sum_ms),
                    "min_ms": min_ms,
                    "max_ms": max_ms,
                    "p50_ms": p50_ms,
                    "p95_ms": p95_ms,
                },
            )


def _row_to_aggregate(row: object) -> MetricAggregate:
    data = dict(row)  # type: ignore[arg-type]
    count = int(data["count"] or 0)
    sum_ms = _float_or_none(data.get("sum_ms"))
    avg = (sum_ms / count) if sum_ms is not None and count > 0 else None
    return MetricAggregate(
        name=str(data["name"]),
        count=count,
        errors=int(data["errors"] or 0),
        p50_ms=_float_or_none(data.get("p50_ms")),
        p95_ms=_float_or_none(data.get("p95_ms")),
        max_ms=_float_or_none(data.get("max_ms")),
        avg_ms=avg,
        min_ms=_float_or_none(data.get("min_ms")),
    )


def _float_or_none(value: object) -> float | None:
    if value is None:
        return None
    return float(value)
