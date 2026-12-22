"""Operator /stats: maintenance-chat gate + load aggregates. No writes, no retention."""

from __future__ import annotations

from yuko.domain.metrics import (
    DEFAULT_STATS_HOURS,
    StatsSnapshot,
)
from yuko.repositories.metrics import MetricsRepository
from yuko.services.metrics.recorder import MetricsRecorder
from yuko.services.metrics.render import StatsRenderer
from yuko.services.operator_gate import MaintenanceOperatorGate
from yuko.settings import ConfigLoader


class StatsService:
    """Operator /stats: ADMIN_IDS only inside MAINTENANCE_CHAT_ID."""

    def __init__(
        self,
        repo: MetricsRepository,
        config: ConfigLoader,
        *,
        recorder: MetricsRecorder | None = None,
        gate: MaintenanceOperatorGate | None = None,
        renderer: StatsRenderer | None = None,
    ) -> None:
        self._repo = repo
        self._config = config
        self._recorder = recorder
        self._gate = gate or MaintenanceOperatorGate(config)
        self._renderer = renderer or StatsRenderer()

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        return self._gate.allowed(user_id=user_id, chat_id=chat_id)

    async def snapshot(self, *, hours: int = DEFAULT_STATS_HOURS) -> StatsSnapshot:
        rows = await self._repo.aggregate_window(hours=hours)
        dropped = self._recorder.dropped if self._recorder is not None else 0
        return StatsSnapshot(hours=int(hours), aggregates=tuple(rows), dropped=dropped)

    async def render(
        self, *, hours: int = DEFAULT_STATS_HOURS, language: str = "uk"
    ) -> str:
        return self._renderer.render(await self.snapshot(hours=hours), language=language)
