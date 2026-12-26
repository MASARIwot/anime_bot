"""In-process scheduler for due watch jobs and work-list reminders."""

from __future__ import annotations

import asyncio
import logging

from yuko.services.gap_notes import GapNoteService
from yuko.services.metrics import MetricsRetentionService
from yuko.services.ops import OpsService
from yuko.services.retention import RetentionService
from yuko.services.summaries import SummaryService
from yuko.services.watch import WatchService
from yuko.services.work_reminders import WorkReminderService

logger = logging.getLogger(__name__)

WATCH_INTERVAL_SECONDS = 60


class Scheduler:
    """Wakes about once a minute and runs due watch tasks and work-list reminders."""

    def __init__(
        self,
        watches: WatchService,
        *,
        ops: OpsService | None = None,
        interval: float = WATCH_INTERVAL_SECONDS,
        summaries: SummaryService | None = None,
        retention: RetentionService | None = None,
        gaps: GapNoteService | None = None,
        metrics_retention: MetricsRetentionService | None = None,
        work_reminders: WorkReminderService | None = None,
    ) -> None:
        self._watches = watches
        self._ops = ops
        self._interval = interval
        self._summaries = summaries
        self._retention = retention
        self._gaps = gaps
        self._metrics_retention = metrics_retention
        self._work_reminders = work_reminders
        self._ticks = 0
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run_once(self) -> list[int]:
        try:
            ran = await self._watches.run_due()
        except Exception as exc:
            logger.warning("Scheduler tick failed: %s", type(exc).__name__)
            if self._ops is not None:
                await self._ops.publish(await self._ops.maintenance_error("scheduler", exc))
            ran = []
        if self._work_reminders is not None:
            try:
                await self._work_reminders.run_due()
            except Exception as exc:
                logger.warning("Work reminder job failed: %s", type(exc).__name__)
                if self._ops is not None:
                    await self._ops.publish(await self._ops.maintenance_error("work_reminders", exc))
        self._ticks += 1
        if self._summaries is not None and self._ticks % 5 == 1:
            try:
                await self._summaries.run()
            except Exception as exc:
                logger.warning("Summary job failed: %s", type(exc).__name__)
                if self._ops is not None:
                    await self._ops.publish(await self._ops.maintenance_error("summaries", exc))
        if self._retention is not None and self._ticks % 30 == 1:
            try:
                await self._retention.run()
            except Exception as exc:
                logger.warning("Retention job failed: %s", type(exc).__name__)
                if self._ops is not None:
                    await self._ops.publish(await self._ops.maintenance_error("retention", exc))
        # Metrics rollup every minute tick — keeps raw short and /stats on aggregates.
        if self._metrics_retention is not None:
            try:
                await self._metrics_retention.run()
            except Exception as exc:
                logger.warning("Metrics retention failed: %s", type(exc).__name__)
                if self._ops is not None:
                    await self._ops.publish(await self._ops.maintenance_error("metrics", exc))
        if self._gaps is not None:
            try:
                await self._gaps.publish_due()
            except Exception as exc:
                logger.warning("Gap note job failed: %s", type(exc).__name__)
                if self._ops is not None:
                    await self._ops.publish(await self._ops.maintenance_error("gap_notes", exc))
        return ran

    async def run(self) -> None:
        while not self._stop.is_set():
            await self.run_once()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except TimeoutError:
                continue
