"""Operator /stats: maintenance-chat gate + render aggregates. No writes, no retention."""

from __future__ import annotations

import html

from yuko.domain.metrics import (
    DEFAULT_STATS_HOURS,
    HOURLY_RETENTION_DAYS,
    MINUTE_KEEP_HOURS,
    RAW_ROLLUP_SECONDS,
    SAMPLE_SAFETY_MAX_ROWS,
    STATS_GROUPS,
    STATS_LABELS,
    MetricAggregate,
)
from yuko.repositories.metrics import MetricsRepository
from yuko.services.metrics.recorder import MetricsRecorder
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
    ) -> None:
        self._repo = repo
        self._config = config
        self._recorder = recorder
        self._gate = gate or MaintenanceOperatorGate(config)

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        return self._gate.allowed(user_id=user_id, chat_id=chat_id)

    async def render(self, *, hours: int = DEFAULT_STATS_HOURS) -> str:
        rows = await self._repo.aggregate_window(hours=hours)
        by_name = {row.name: row for row in rows}
        lines = [
            "<b>Yuko /stats</b>",
            f"Вікно: останні {int(hours)} год (minute rollups + сирий кінчик)",
        ]
        if self._recorder is not None and self._recorder.dropped:
            lines.append(f"Черга: відкинуто {self._recorder.dropped} (backpressure)")
        total = sum(row.count for row in rows)
        if total == 0:
            lines.append("")
            lines.append("Поки немає семплів у вікні.")
            lines.append(_retention_footnote())
            return "\n".join(lines)

        for title, names in STATS_GROUPS:
            group_rows = [by_name[name] for name in names if name in by_name]
            if not group_rows:
                continue
            lines.append("")
            lines.append(f"<b>{html.escape(title)}</b>")
            for row in group_rows:
                lines.append(_format_row(row))

        known = {name for _, names in STATS_GROUPS for name in names}
        extras = [row for row in rows if row.name not in known]
        if extras:
            lines.append("")
            lines.append("<b>Other</b>")
            for row in extras:
                lines.append(_format_row(row))

        lines.append("")
        lines.append(_retention_footnote())
        return "\n".join(lines)


def _retention_footnote() -> str:
    return (
        f"<i>Retention: raw→minute ~{RAW_ROLLUP_SECONDS}s; "
        f"minute {MINUTE_KEEP_HOURS} год → hour; "
        f"hourly {HOURLY_RETENTION_DAYS} дн. "
        f"Max raw {SAMPLE_SAFETY_MAX_ROWS:,} лише як запобіжник.</i>"
    )


def _format_row(row: MetricAggregate) -> str:
    label = html.escape(STATS_LABELS.get(row.name, row.name))
    p50 = _ms(row.p50_ms)
    p95 = _ms(row.p95_ms)
    mx = _ms(row.max_ms)
    err = f" err={row.errors}" if row.errors else ""
    return f"• {label}: n={row.count}{err}  p50={p50}  p95={p95}  max={mx}"


def _ms(value: float | None) -> str:
    if value is None:
        return "—"
    if value < 10:
        return f"{value:.1f}ms"
    return f"{value:.0f}ms"
