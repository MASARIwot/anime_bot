"""Operator metrics domain: samples, aggregates, names, retention policy.

No I/O. Services and repositories depend on these shapes — not the reverse.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final


class MetricName:
    """Stable metric keys recorded on the hot path and shown in /stats."""

    HANDLER_TURN: Final = "handler.turn"
    LLM_VIBE: Final = "llm.vibe"
    LLM_INTENT: Final = "llm.intent"
    LLM_REPLY: Final = "llm.reply"
    TOOL_ANIME: Final = "tool.anime"
    TOOL_STEAM: Final = "tool.steam"
    TOOL_WEB: Final = "tool.web"
    TOOL_FRANCHISE: Final = "tool.franchise"
    TOOL_STEAM_NEWS: Final = "tool.steam_news"
    TOOL_ENTITY_LOOKUP: Final = "tool.entity_lookup"
    CATALOG_BROWSE_MENU: Final = "catalog_browse.menu"
    CATALOG_BROWSE_CARD: Final = "catalog_browse.card"


# Age TTL + downsample (primary). Max raw rows is emergency backpressure only.
RAW_ROLLUP_SECONDS: Final = 90
SAMPLE_SAFETY_TTL_HOURS: Final = 6
MINUTE_KEEP_HOURS: Final = 48
HOURLY_RETENTION_DAYS: Final = 14
SAMPLE_SAFETY_MAX_ROWS: Final = 20_000
DEFAULT_STATS_HOURS: Final = 24

# Display groups for Support /stats (order matters).
STATS_GROUPS: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("Handlers", (MetricName.HANDLER_TURN,)),
    ("LLM", (MetricName.LLM_VIBE, MetricName.LLM_INTENT, MetricName.LLM_REPLY)),
    (
        "External tools",
        (
            MetricName.TOOL_ANIME,
            MetricName.TOOL_STEAM,
            MetricName.TOOL_WEB,
            MetricName.TOOL_FRANCHISE,
            MetricName.TOOL_STEAM_NEWS,
            MetricName.TOOL_ENTITY_LOOKUP,
        ),
    ),
    (
        "Catalog browse",
        (MetricName.CATALOG_BROWSE_MENU, MetricName.CATALOG_BROWSE_CARD),
    ),
)

STATS_LABELS: Final[dict[str, str]] = {
    MetricName.HANDLER_TURN: "turn",
    MetricName.LLM_VIBE: "vibe",
    MetricName.LLM_INTENT: "intent",
    MetricName.LLM_REPLY: "reply",
    MetricName.TOOL_ANIME: "anime",
    MetricName.TOOL_STEAM: "steam",
    MetricName.TOOL_WEB: "web",
    MetricName.TOOL_FRANCHISE: "franchise",
    MetricName.TOOL_STEAM_NEWS: "steam_news",
    MetricName.TOOL_ENTITY_LOOKUP: "entity_lookup",
    MetricName.CATALOG_BROWSE_MENU: "menu",
    MetricName.CATALOG_BROWSE_CARD: "card",
}


@dataclass(frozen=True, slots=True)
class MetricSample:
    name: str
    duration_ms: float
    ok: bool = True


@dataclass(frozen=True, slots=True)
class MetricAggregate:
    name: str
    count: int
    errors: int
    p50_ms: float | None
    p95_ms: float | None
    max_ms: float | None
    avg_ms: float | None = None
    min_ms: float | None = None


@dataclass(frozen=True, slots=True)
class MetricsMaintenanceResult:
    minutes_rolled: int = 0
    hours_rolled: int = 0
    samples_deleted: int = 0
    minutes_deleted: int = 0
    hourly_deleted: int = 0
    samples_capped: int = 0


@dataclass(frozen=True, slots=True)
class MetricBucketRow:
    name: str
    bucket: datetime
    count: int
    errors: int
    sum_ms: float
    min_ms: float | None
    max_ms: float | None
    p50_ms: float | None
    p95_ms: float | None
