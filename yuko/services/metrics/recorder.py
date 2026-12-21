"""Non-blocking write path: enqueue samples, flush in a background task."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Protocol

from yuko.domain.metrics import MetricSample
from yuko.repositories.metrics import MetricsRepository

logger = logging.getLogger(__name__)

QUEUE_MAX = 2_000
FLUSH_BATCH = 64
FLUSH_INTERVAL_SECONDS = 0.5


class SampleSink(Protocol):
    """Hot-path recorder. ``record`` must never await I/O."""

    def record(self, name: str, duration_ms: float, *, ok: bool = True) -> None: ...


class MetricsRecorder:
    """Fire-and-forget sample queue. ``record`` never awaits Postgres."""

    def __init__(
        self,
        repo: MetricsRepository,
        *,
        max_queue: int = QUEUE_MAX,
        batch_size: int = FLUSH_BATCH,
        flush_interval: float = FLUSH_INTERVAL_SECONDS,
    ) -> None:
        self._repo = repo
        self._queue: asyncio.Queue[MetricSample | None] = asyncio.Queue(maxsize=max_queue)
        self._batch_size = batch_size
        self._flush_interval = flush_interval
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self.dropped = 0
        self.flushed = 0

    def record(self, name: str, duration_ms: float, *, ok: bool = True) -> None:
        sample = MetricSample(name=name, duration_ms=max(0.0, float(duration_ms)), ok=ok)
        try:
            self._queue.put_nowait(sample)
        except asyncio.QueueFull:
            self.dropped += 1

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="yuko-metrics-recorder")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is None:
            return
        try:
            self._queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
        try:
            await asyncio.wait_for(self._task, timeout=5.0)
        except (TimeoutError, asyncio.CancelledError):
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _run(self) -> None:
        batch: list[MetricSample] = []
        while not self._stop.is_set():
            item = await self._next_item()
            if item is None:
                break
            batch.append(item)
            while len(batch) < self._batch_size:
                try:
                    extra = self._queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if extra is None:
                    await self._flush(batch)
                    batch.clear()
                    return
                batch.append(extra)
            await self._flush(batch)
            batch.clear()
        if batch:
            await self._flush(batch)

    async def _next_item(self) -> MetricSample | None:
        while not self._stop.is_set():
            try:
                return await asyncio.wait_for(self._queue.get(), timeout=self._flush_interval)
            except TimeoutError:
                if self._stop.is_set():
                    return None
                continue
        return None

    async def _flush(self, batch: Sequence[MetricSample]) -> None:
        if not batch:
            return
        try:
            written = await self._repo.insert_samples(batch)
            self.flushed += written
        except Exception:
            logger.warning("Metrics flush failed (%s samples)", len(batch), exc_info=True)
