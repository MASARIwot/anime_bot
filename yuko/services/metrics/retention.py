"""Age TTL + minute/hour downsample. Owns bounded growth — not /stats rendering."""

from __future__ import annotations

import logging

from yuko.domain.metrics import (
    HOURLY_RETENTION_DAYS,
    MINUTE_KEEP_HOURS,
    RAW_ROLLUP_SECONDS,
    SAMPLE_SAFETY_MAX_ROWS,
    SAMPLE_SAFETY_TTL_HOURS,
    MetricsMaintenanceResult,
)
from yuko.repositories.metrics import MetricsRepository

logger = logging.getLogger(__name__)


class MetricsRetentionService:
    """Fold raw → minute → hour by age; safety TTL/cap only as backstop."""

    def __init__(self, repo: MetricsRepository) -> None:
        self._repo = repo

    async def run(self) -> MetricsMaintenanceResult:
        minutes = await self._repo.rollup_raw_to_minute(older_than_seconds=RAW_ROLLUP_SECONDS)
        hours = await self._repo.rollup_minute_to_hour(keep_minute_hours=MINUTE_KEEP_HOURS)
        # Safety: drop any raw that somehow outlived rollup (lag / crash).
        samples_deleted = await self._repo.delete_samples_older_than(hours=SAMPLE_SAFETY_TTL_HOURS)
        # Minutes older than keep window should already be folded; TTL is a belt.
        minutes_deleted = await self._repo.delete_minutes_older_than(hours=MINUTE_KEEP_HOURS)
        hourly_deleted = await self._repo.delete_hourly_older_than(days=HOURLY_RETENTION_DAYS)
        capped = await self._repo.cap_samples(max_rows=SAMPLE_SAFETY_MAX_ROWS)
        result = MetricsMaintenanceResult(
            minutes_rolled=minutes,
            hours_rolled=hours,
            samples_deleted=samples_deleted,
            minutes_deleted=minutes_deleted,
            hourly_deleted=hourly_deleted,
            samples_capped=capped,
        )
        if any(
            (
                result.minutes_rolled,
                result.hours_rolled,
                result.samples_deleted,
                result.minutes_deleted,
                result.hourly_deleted,
                result.samples_capped,
            )
        ):
            logger.info(
                "Metrics retention minutes=%s hours=%s raw_ttl=%s min_ttl=%s hour_ttl=%s cap=%s",
                result.minutes_rolled,
                result.hours_rolled,
                result.samples_deleted,
                result.minutes_deleted,
                result.hourly_deleted,
                result.samples_capped,
            )
        return result
