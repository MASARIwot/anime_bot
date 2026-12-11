"""In-process scheduler for due watch jobs."""

from __future__ import annotations

import asyncio
import logging

from yuko.services.ops import OpsService
from yuko.services.watch import WatchService

logger = logging.getLogger(__name__)

WATCH_INTERVAL_SECONDS = 60


class Scheduler:
    """Wakes about once a minute and runs due watch tasks."""

    def __init__(
        self,
        watches: WatchService,
        *,
        ops: OpsService | None = None,
        interval: float = WATCH_INTERVAL_SECONDS,
    ) -> None:
        self._watches = watches
        self._ops = ops
        self._interval = interval
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run_once(self) -> list[int]:
        try:
            return await self._watches.run_due()
        except Exception as exc:
            logger.warning("Scheduler tick failed: %s", type(exc).__name__)
            if self._ops is not None:
                await self._ops.publish(await self._ops.maintenance_error("scheduler", exc))
            return []

    async def run(self) -> None:
        while not self._stop.is_set():
            await self.run_once()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except TimeoutError:
                continue
