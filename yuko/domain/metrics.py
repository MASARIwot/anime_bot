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
    TOOL_STOCK: Final = "tool.stock"
    TOOL_ENTITY_LOOKUP: Final = "tool.entity_lookup"
    CATALOG_BROWSE_MENU: Final = "catalog_browse.menu"
    CATALOG_BROWSE_CARD: Final = "catalog_browse.card"
    API_JIKAN: Final = "api.jikan"
    API_ANILIST: Final = "api.anilist"
    API_MIKAI: Final = "api.mikai"
    API_STEAM: Final = "api.steam"
    API_STEAM_NEWS: Final = "api.steam_news"
    API_DDG: Final = "api.ddg"
    API_GALLERY40K: Final = "api.gallery40k"
    API_FANDOM: Final = "api.fandom"
    API_TELEGRAPH: Final = "api.telegraph"
    API_GENSHIN: Final = "api.genshin"
    API_STARRAIL: Final = "api.starrail"
    API_WARHAMMER: Final = "api.warhammer"
    API_STOCK: Final = "api.stock"
    API_IMAGE: Final = "api.image"
    API_OTHER: Final = "api.other"


# Age TTL + downsample (primary). Max raw rows is emergency backpressure only.
RAW_ROLLUP_SECONDS: Final = 90
SAMPLE_SAFETY_TTL_HOURS: Final = 6
MINUTE_KEEP_HOURS: Final = 48
HOURLY_RETENTION_DAYS: Final = 14
SAMPLE_SAFETY_MAX_ROWS: Final = 20_000
DEFAULT_STATS_HOURS: Final = 6

# Display groups for operator /stats (order matters). Titles are i18n keys.
STATS_GROUP_HANDLERS: Final = "handlers"
STATS_GROUP_LLM: Final = "llm"
STATS_GROUP_TOOLS: Final = "tools"
STATS_GROUP_CATALOG: Final = "catalog"
STATS_GROUP_HTTP: Final = "http"
STATS_GROUP_OTHER: Final = "other"

STATS_GROUPS: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    (STATS_GROUP_HANDLERS, (MetricName.HANDLER_TURN,)),
    (STATS_GROUP_LLM, (MetricName.LLM_VIBE, MetricName.LLM_INTENT, MetricName.LLM_REPLY)),
    (
        STATS_GROUP_TOOLS,
        (
            MetricName.TOOL_ANIME,
            MetricName.TOOL_STEAM,
            MetricName.TOOL_WEB,
            MetricName.TOOL_FRANCHISE,
            MetricName.TOOL_STEAM_NEWS,
            MetricName.TOOL_STOCK,
            MetricName.TOOL_ENTITY_LOOKUP,
        ),
    ),
    (
        STATS_GROUP_CATALOG,
        (MetricName.CATALOG_BROWSE_MENU, MetricName.CATALOG_BROWSE_CARD),
    ),
    (
        STATS_GROUP_HTTP,
        (
            MetricName.API_JIKAN,
            MetricName.API_ANILIST,
            MetricName.API_MIKAI,
            MetricName.API_STEAM,
            MetricName.API_STEAM_NEWS,
            MetricName.API_DDG,
            MetricName.API_GALLERY40K,
            MetricName.API_FANDOM,
            MetricName.API_TELEGRAPH,
            MetricName.API_GENSHIN,
            MetricName.API_STARRAIL,
            MetricName.API_WARHAMMER,
            MetricName.API_STOCK,
            MetricName.API_IMAGE,
            MetricName.API_OTHER,
        ),
    ),
)

# Short fallback labels when a metric has no i18n row.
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
    MetricName.TOOL_STOCK: "stock",
    MetricName.TOOL_ENTITY_LOOKUP: "entity_lookup",
    MetricName.CATALOG_BROWSE_MENU: "menu",
    MetricName.CATALOG_BROWSE_CARD: "card",
    MetricName.API_JIKAN: "jikan",
    MetricName.API_ANILIST: "anilist",
    MetricName.API_MIKAI: "mikai",
    MetricName.API_STEAM: "steam",
    MetricName.API_STEAM_NEWS: "steam_news",
    MetricName.API_DDG: "ddg",
    MetricName.API_GALLERY40K: "gallery40k",
    MetricName.API_FANDOM: "fandom",
    MetricName.API_TELEGRAPH: "telegraph",
    MetricName.API_GENSHIN: "genshin",
    MetricName.API_STARRAIL: "starrail",
    MetricName.API_WARHAMMER: "warhammer",
    MetricName.API_STOCK: "stock",
    MetricName.API_IMAGE: "image",
    MetricName.API_OTHER: "other",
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
class StatsSnapshot:
    """Read-only window for /stats rendering. Collection fills this; layout does not."""

    hours: int
    aggregates: tuple[MetricAggregate, ...]
    dropped: int = 0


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
