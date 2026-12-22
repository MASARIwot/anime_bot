"""Operator /stats HTML layout. Collection stays in StatsService.

Telegram cannot color text or draw a real table. This renderer emits a
monospace ``<pre>`` table and colored status marks so errors and latency
stand out. Copy is Ukrainian by default.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Final

from yuko.domain.metrics import (
    HOURLY_RETENTION_DAYS,
    MINUTE_KEEP_HOURS,
    RAW_ROLLUP_SECONDS,
    SAMPLE_SAFETY_MAX_ROWS,
    STATS_GROUP_OTHER,
    STATS_GROUPS,
    STATS_LABELS,
    MetricAggregate,
    StatsSnapshot,
)
from yuko.i18n import catalog

STATUS_OK: Final = "🟢"
STATUS_SLOW: Final = "🟡"
STATUS_FAIL: Final = "🔴"
SLOW_P95_MS: Final = 2_000.0
SLOW_MAX_MS: Final = 5_000.0
# Phone Telegram wraps proportional text near this width; keep retention phrases intact.
RETENTION_LINE_MAX: Final = 36
_STATUS_WIDTH: Final = 2
_ERR_NONE: Final = "·"


@dataclass(frozen=True, slots=True)
class _StatsCopy:
    title: str
    window: str
    window_detail: str
    legend: str
    dropped: str
    empty: str
    retention_title: str
    groups: dict[str, str]
    labels: dict[str, str]
    col_name: str
    col_n: str
    col_err: str
    col_p50: str
    col_p95: str
    col_max: str
    unit_ms: str
    unit_s: str
    thousands_sep: str
    retention_raw: str
    retention_minute: str
    retention_hourly: str
    retention_cap: str
    retention_cap_note: str


def _copy(language: str) -> _StatsCopy:
    strings = catalog(language)
    return _StatsCopy(
        title=strings.STATS_TITLE,
        window=strings.STATS_WINDOW,
        window_detail=strings.STATS_WINDOW_DETAIL,
        legend=strings.STATS_LEGEND,
        dropped=strings.STATS_DROPPED,
        empty=strings.STATS_EMPTY,
        retention_title=strings.STATS_RETENTION_TITLE,
        groups=strings.STATS_GROUP_TITLES,
        labels=strings.STATS_METRIC_LABELS,
        col_name=strings.STATS_COL_NAME,
        col_n=strings.STATS_COL_N,
        col_err=strings.STATS_COL_ERR,
        col_p50=strings.STATS_COL_P50,
        col_p95=strings.STATS_COL_P95,
        col_max=strings.STATS_COL_MAX,
        unit_ms=strings.STATS_UNIT_MS,
        unit_s=strings.STATS_UNIT_S,
        thousands_sep=strings.STATS_THOUSANDS_SEP,
        retention_raw=strings.STATS_RETENTION_RAW,
        retention_minute=strings.STATS_RETENTION_MINUTE,
        retention_hourly=strings.STATS_RETENTION_HOURLY,
        retention_cap=strings.STATS_RETENTION_CAP,
        retention_cap_note=strings.STATS_RETENTION_CAP_NOTE,
    )


class StatsRenderer:
    """Turn a StatsSnapshot into Telegram HTML. No I/O."""

    def render(self, snapshot: StatsSnapshot, *, language: str = "uk") -> str:
        copy = _copy(language)
        lines = [
            f"<b>{html.escape(copy.title)}</b>",
            html.escape(copy.window.format(hours=int(snapshot.hours))),
            html.escape(copy.window_detail),
            html.escape(copy.legend),
        ]
        if snapshot.dropped:
            lines.append(html.escape(copy.dropped.format(count=snapshot.dropped)))

        by_name = {row.name: row for row in snapshot.aggregates}
        total = sum(row.count for row in snapshot.aggregates)
        if total == 0:
            lines.append("")
            lines.append(html.escape(copy.empty))
            lines.extend(_retention_block(copy))
            return "\n".join(lines)

        for group_id, names in STATS_GROUPS:
            group_rows = [by_name[name] for name in names if name in by_name]
            if not group_rows:
                continue
            lines.append("")
            lines.append(f"<b>{html.escape(copy.groups[group_id])}</b>")
            lines.append(_pre_table(group_rows, copy))

        known = {name for _, names in STATS_GROUPS for name in names}
        extras = [row for row in snapshot.aggregates if row.name not in known]
        if extras:
            lines.append("")
            lines.append(f"<b>{html.escape(copy.groups[STATS_GROUP_OTHER])}</b>")
            lines.append(_pre_table(extras, copy))

        lines.extend(_retention_block(copy))
        return "\n".join(lines)


def status_mark(row: MetricAggregate) -> str:
    """🔴 on any error; 🟡 when latency is high; otherwise 🟢."""
    if row.errors:
        return STATUS_FAIL
    p95 = row.p95_ms or 0.0
    peak = row.max_ms or 0.0
    if p95 >= SLOW_P95_MS or peak >= SLOW_MAX_MS:
        return STATUS_SLOW
    return STATUS_OK


def format_duration(value: float | None, *, language: str = "uk") -> str:
    copy = _copy(language)
    return _duration(value, copy)


def retention_plain_lines(language: str = "uk") -> tuple[str, ...]:
    """Unmarked retention phrases, used by tests to lock wrap-safe lines."""
    return tuple(_retention_plain(_copy(language)))


def _retention_block(copy: _StatsCopy) -> list[str]:
    lines = ["", html.escape(copy.retention_title)]
    lines.extend(html.escape(line) for line in _retention_plain(copy))
    return lines


def _retention_plain(copy: _StatsCopy) -> list[str]:
    cap = _group_int(SAMPLE_SAFETY_MAX_ROWS, copy.thousands_sep)
    return [
        copy.retention_raw.format(seconds=RAW_ROLLUP_SECONDS),
        copy.retention_minute.format(hours=MINUTE_KEEP_HOURS),
        copy.retention_hourly.format(days=HOURLY_RETENTION_DAYS),
        copy.retention_cap.format(limit=cap),
        copy.retention_cap_note,
    ]


def _pre_table(rows: list[MetricAggregate], copy: _StatsCopy) -> str:
    rendered = [_row_cells(row, copy) for row in rows]
    name_w = max(len(copy.col_name), *(len(cells[1]) for cells in rendered))
    n_w = max(len(copy.col_n), *(len(cells[2]) for cells in rendered))
    err_w = max(len(copy.col_err), *(len(cells[3]) for cells in rendered))
    p50_w = max(len(copy.col_p50), *(len(cells[4]) for cells in rendered))
    p95_w = max(len(copy.col_p95), *(len(cells[5]) for cells in rendered))
    max_w = max(len(copy.col_max), *(len(cells[6]) for cells in rendered))
    header = _format_table_line(
        mark=" " * _STATUS_WIDTH,
        name=copy.col_name,
        n=copy.col_n,
        err=copy.col_err,
        p50=copy.col_p50,
        p95=copy.col_p95,
        peak=copy.col_max,
        name_w=name_w,
        n_w=n_w,
        err_w=err_w,
        p50_w=p50_w,
        p95_w=p95_w,
        max_w=max_w,
    )
    body = [
        _format_table_line(
            mark=cells[0],
            name=cells[1],
            n=cells[2],
            err=cells[3],
            p50=cells[4],
            p95=cells[5],
            peak=cells[6],
            name_w=name_w,
            n_w=n_w,
            err_w=err_w,
            p50_w=p50_w,
            p95_w=p95_w,
            max_w=max_w,
        )
        for cells in rendered
    ]
    table = "\n".join([header, *body])
    return f"<pre>{html.escape(table)}</pre>"


def _row_cells(row: MetricAggregate, copy: _StatsCopy) -> tuple[str, ...]:
    label = copy.labels.get(row.name, STATS_LABELS.get(row.name, row.name))
    err = str(row.errors) if row.errors else _ERR_NONE
    return (
        status_mark(row),
        label,
        str(row.count),
        err,
        _duration(row.p50_ms, copy),
        _duration(row.p95_ms, copy),
        _duration(row.max_ms, copy),
    )


def _format_table_line(
    *,
    mark: str,
    name: str,
    n: str,
    err: str,
    p50: str,
    p95: str,
    peak: str,
    name_w: int,
    n_w: int,
    err_w: int,
    p50_w: int,
    p95_w: int,
    max_w: int,
) -> str:
    return (
        f"{mark} {name.ljust(name_w)} {n.rjust(n_w)} {err.rjust(err_w)} "
        f"{p50.rjust(p50_w)} {p95.rjust(p95_w)} {peak.rjust(max_w)}"
    )


def _duration(value: float | None, copy: _StatsCopy) -> str:
    if value is None:
        return "—"
    if value >= 1000:
        return f"{value / 1000:.1f}{copy.unit_s}"
    if value < 10:
        return f"{value:.1f}{copy.unit_ms}"
    return f"{value:.0f}{copy.unit_ms}"


def _group_int(value: int, separator: str) -> str:
    return f"{value:,}".replace(",", separator)
