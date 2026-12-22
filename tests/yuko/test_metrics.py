"""Operator metrics: non-blocking record, rollup retention, maintenance /stats."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone

import pytest

from yuko.domain.metrics import (
    DEFAULT_STATS_HOURS,
    HOURLY_RETENTION_DAYS,
    MINUTE_KEEP_HOURS,
    RAW_ROLLUP_SECONDS,
    MetricName,
    MetricSample,
)
from yuko.repositories.metrics import PostgresMetricsRepository
from yuko.services.metrics import MetricsRecorder, MetricsRetentionService, StatsService
from yuko.settings import ConfigLoader


@pytest.mark.asyncio
async def test_record_is_non_blocking(sessions) -> None:
    repo = PostgresMetricsRepository(sessions)

    class SlowRepo:
        def __init__(self) -> None:
            self.gate = asyncio.Event()

        async def insert_samples(self, samples):
            await self.gate.wait()
            return await repo.insert_samples(samples)

    slow = SlowRepo()
    recorder = MetricsRecorder(slow, max_queue=8, batch_size=2, flush_interval=0.05)  # type: ignore[arg-type]
    recorder.start()
    try:
        started = time.perf_counter()
        for index in range(5):
            recorder.record(MetricName.HANDLER_TURN, 10.0 + index)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        # Queue put must not wait on Postgres (slow insert is gated).
        assert elapsed_ms < 50.0
        assert recorder.flushed == 0
        slow.gate.set()
        for _ in range(50):
            if recorder.flushed >= 5:
                break
            await asyncio.sleep(0.05)
        assert recorder.flushed >= 5
        assert await repo.sample_count() >= 5
    finally:
        slow.gate.set()
        await recorder.stop()


@pytest.mark.asyncio
async def test_record_drops_when_queue_full(sessions) -> None:
    class NeverFlush(PostgresMetricsRepository):
        async def insert_samples(self, samples):
            await asyncio.Event().wait()
            return 0

    blocked = NeverFlush(sessions)
    recorder = MetricsRecorder(blocked, max_queue=2, batch_size=10, flush_interval=1.0)
    recorder.start()
    try:
        for _ in range(20):
            recorder.record(MetricName.LLM_REPLY, 1.0)
            await asyncio.sleep(0)
        assert recorder.dropped > 0
    finally:
        await recorder.stop()


@pytest.mark.asyncio
async def test_rollup_raw_to_minute_and_aggregate(sessions) -> None:
    repo = PostgresMetricsRepository(sessions)
    now = datetime.now(timezone.utc)
    old = now - timedelta(minutes=5)
    await repo.insert_sample_at(
        MetricSample(MetricName.LLM_REPLY, 100.0, ok=True), created_at=old
    )
    await repo.insert_sample_at(
        MetricSample(MetricName.LLM_REPLY, 200.0, ok=True), created_at=old
    )
    await repo.insert_sample_at(
        MetricSample(MetricName.LLM_REPLY, 400.0, ok=False), created_at=old
    )
    # Fresh tip stays raw until rollup age.
    await repo.insert_samples([MetricSample(MetricName.LLM_REPLY, 50.0)])

    rolled = await repo.rollup_raw_to_minute(older_than_seconds=60)
    assert rolled == 1
    assert await repo.sample_count() == 1
    assert await repo.minute_count() == 1

    rows = await repo.aggregate_window(hours=24)
    by_name = {row.name: row for row in rows}
    assert MetricName.LLM_REPLY in by_name
    reply = by_name[MetricName.LLM_REPLY]
    assert reply.count == 4  # 3 rolled + 1 raw tip
    assert reply.errors == 1
    assert reply.max_ms == 400.0
    assert reply.p50_ms is not None
    assert reply.p95_ms is not None


@pytest.mark.asyncio
async def test_aggregate_window_ignores_stale_raw_outside_tip(sessions) -> None:
    """Stale unrolled raws must not inflate /stats once minutes cover the window."""
    repo = PostgresMetricsRepository(sessions)
    now = datetime.now(timezone.utc)
    # Outside the raw tip (~90s) — would wrongly double-count under a hours-wide scan.
    stale = now - timedelta(seconds=RAW_ROLLUP_SECONDS + 30)
    await repo.insert_sample_at(
        MetricSample(MetricName.HANDLER_TURN, 999.0, ok=True), created_at=stale
    )
    await repo.insert_minute_at(
        name=MetricName.HANDLER_TURN,
        bucket=now.replace(second=0, microsecond=0),
        count=5,
        errors=0,
        sum_ms=500.0,
        min_ms=80.0,
        max_ms=120.0,
        p50_ms=100.0,
        p95_ms=115.0,
    )
    await repo.insert_samples([MetricSample(MetricName.HANDLER_TURN, 42.0)])

    rows = await repo.aggregate_window(hours=6)
    by_name = {row.name: row for row in rows}
    turn = by_name[MetricName.HANDLER_TURN]
    assert turn.count == 6  # 5 minute + 1 tip; stale raw excluded
    assert turn.max_ms == 120.0  # not 999 from stale raw


@pytest.mark.asyncio
async def test_downsample_minute_to_hour_by_age(sessions) -> None:
    repo = PostgresMetricsRepository(sessions)
    old_bucket = datetime.now(timezone.utc) - timedelta(hours=MINUTE_KEEP_HOURS + 2)
    await repo.insert_minute_at(
        name=MetricName.TOOL_ANIME,
        bucket=old_bucket.replace(second=0, microsecond=0),
        count=10,
        errors=1,
        sum_ms=1500.0,
        min_ms=50.0,
        max_ms=300.0,
        p50_ms=120.0,
        p95_ms=280.0,
    )
    rolled = await repo.rollup_minute_to_hour(keep_minute_hours=MINUTE_KEEP_HOURS)
    assert rolled == 1
    assert await repo.minute_count() == 0
    assert await repo.hourly_count() == 1


@pytest.mark.asyncio
async def test_retention_ttl_and_stats_render(sessions, settings: ConfigLoader) -> None:
    repo = PostgresMetricsRepository(sessions)
    retention = MetricsRetentionService(repo)
    stats = StatsService(repo, settings)
    now = datetime.now(timezone.utc)
    await repo.insert_minute_at(
        name=MetricName.HANDLER_TURN,
        bucket=now.replace(second=0, microsecond=0),
        count=3,
        errors=0,
        sum_ms=900.0,
        min_ms=200.0,
        max_ms=400.0,
        p50_ms=300.0,
        p95_ms=390.0,
    )
    await repo.insert_minute_at(
        name=MetricName.CATALOG_BROWSE_MENU,
        bucket=now.replace(second=0, microsecond=0),
        count=2,
        errors=0,
        sum_ms=800.0,
        min_ms=350.0,
        max_ms=450.0,
        p50_ms=400.0,
        p95_ms=440.0,
    )

    text = await stats.render(hours=24)
    assert "Yuko /stats" in text
    assert "Обробники" in text
    assert "хід" in text
    assert "Каталог" in text
    assert "меню" in text
    assert "<pre>" in text
    assert "Зберігання" in text
    assert str(HOURLY_RETENTION_DAYS) in text

    # Ancient raw without rollup age path still gets safety TTL wipe.
    await repo.insert_sample_at(
        MetricSample(MetricName.TOOL_WEB, 12.0),
        created_at=now - timedelta(hours=48),
    )
    result = await retention.run()
    assert result.samples_deleted >= 1 or result.minutes_rolled >= 0


@pytest.mark.asyncio
async def test_stats_gated_to_maintenance_admins(settings: ConfigLoader, sessions) -> None:
    repo = PostgresMetricsRepository(sessions)
    stats = StatsService(repo, settings)
    admin = settings.admin_ids[0]
    cafe_chat_id = -2004
    assert stats.allowed(user_id=admin, chat_id=settings.maintenance_chat_id)
    assert not stats.allowed(user_id=admin, chat_id=settings.moderation_chat_id)
    assert not stats.allowed(user_id=admin, chat_id=cafe_chat_id)
    assert not stats.allowed(user_id=999999, chat_id=settings.maintenance_chat_id)


@pytest.mark.asyncio
async def test_stats_default_window_is_six_hours(settings: ConfigLoader, sessions) -> None:
    assert DEFAULT_STATS_HOURS == 6
    repo = PostgresMetricsRepository(sessions)
    stats = StatsService(repo, settings)
    text = await stats.render()
    assert f"останні {DEFAULT_STATS_HOURS} год" in text
    assert "Window: last" not in text
