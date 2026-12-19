"""Steam store game facts and official news. No I/O."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class SteamNewsBoardKind(StrEnum):
    """Which Steam news board a pick or back action belongs to."""

    UNNAMED = "unnamed"
    NAMED = "named"


@dataclass(frozen=True, slots=True)
class SteamGame:
    """One Steam store app resolved by name."""

    app_id: int
    name: str
    price: str
    platforms: tuple[str, ...]
    summary: str
    image_url: str | None = None
    source_url: str | None = None
    is_free: bool = False


@dataclass(frozen=True, slots=True)
class SteamNewsSeed:
    """A game the unnamed Steam news board always checks."""

    app_id: int
    name_uk: str
    name_en: str

    def name_for(self, language: str) -> str:
        if (language or "").strip().lower() == "en":
            return self.name_en
        return self.name_uk


# Games people already ask about in the café. The unnamed board is this seed, not all of Steam.
STEAM_NEWS_SEEDS: tuple[SteamNewsSeed, ...] = (
    SteamNewsSeed(292030, "Відьмак 3", "The Witcher 3"),
    SteamNewsSeed(1145360, "Hades", "Hades"),
    SteamNewsSeed(1245620, "Elden Ring", "Elden Ring"),
    SteamNewsSeed(1091500, "Cyberpunk 2077", "Cyberpunk 2077"),
    SteamNewsSeed(1086940, "Baldur's Gate 3", "Baldur's Gate 3"),
    SteamNewsSeed(413150, "Stardew Valley", "Stardew Valley"),
)


@dataclass(frozen=True, slots=True)
class SteamNewsItem:
    """One official Steam store news post."""

    app_id: int
    game_name: str
    title: str
    published_at: datetime | None
    date_label: str
    blurb: str
    url: str

    def as_snapshot(self) -> dict[str, Any]:
        """JSON-ready snapshot for pending-action storage."""
        published = None
        if self.published_at is not None:
            stamp = self.published_at
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            published = stamp.isoformat()
        return {
            "app_id": self.app_id,
            "game_name": self.game_name,
            "title": self.title,
            "published_at": published,
            "date_label": self.date_label,
            "blurb": self.blurb,
            "url": self.url,
        }

    @classmethod
    def from_snapshot(cls, raw: Mapping[str, Any] | None) -> SteamNewsItem | None:
        if not isinstance(raw, Mapping):
            return None
        title = str(raw.get("title") or "").strip()
        url = str(raw.get("url") or "").strip()
        if not title or not url:
            return None
        try:
            app_id = int(raw.get("app_id") or 0)
        except (TypeError, ValueError):
            return None
        if app_id <= 0:
            return None
        published_raw = raw.get("published_at")
        published_at: datetime | None = None
        if isinstance(published_raw, str) and published_raw.strip():
            try:
                published_at = datetime.fromisoformat(published_raw)
            except ValueError:
                published_at = None
        return cls(
            app_id=app_id,
            game_name=str(raw.get("game_name") or "").strip(),
            title=title,
            published_at=published_at,
            date_label=str(raw.get("date_label") or "").strip(),
            blurb=str(raw.get("blurb") or "").strip(),
            url=url,
        )


@dataclass(frozen=True, slots=True)
class SteamNewsFeed:
    """Official headlines for one app, or a merged unnamed board."""

    items: tuple[SteamNewsItem, ...]
    language: str
    query: str = ""
    app_id: int | None = None
    game_name: str = ""
    english_only: bool = False
    missed: bool = False

    @property
    def empty(self) -> bool:
        return not self.items and not self.missed


@dataclass(frozen=True, slots=True)
class SteamNewsAsk:
    """A free-text Steam news request after routing."""

    named: bool
    query: str | None
    steam_cued: bool


@dataclass(frozen=True, slots=True)
class SteamNewsPick:
    """Pending pick payload for one headline."""

    item: SteamNewsItem
    language: str
    board: SteamNewsBoardKind
    query: str | None = None
    game_name: str = ""
    app_id: int | None = None

    def as_payload(self) -> dict[str, Any]:
        return {
            "item": self.item.as_snapshot(),
            "language": self.language,
            "board": self.board.value,
            "query": self.query,
            "game_name": self.game_name,
            "app_id": self.app_id,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any] | None) -> SteamNewsPick | None:
        if not isinstance(payload, Mapping):
            return None
        item = SteamNewsItem.from_snapshot(payload.get("item") if isinstance(payload.get("item"), Mapping) else None)
        if item is None:
            return None
        language = str(payload.get("language") or "uk")
        if language not in {"uk", "en"}:
            language = "uk"
        board_raw = str(payload.get("board") or SteamNewsBoardKind.UNNAMED.value)
        try:
            board = SteamNewsBoardKind(board_raw)
        except ValueError:
            board = SteamNewsBoardKind.UNNAMED
        query = payload.get("query")
        query_text = str(query).strip() if query else None
        app_id_raw = payload.get("app_id")
        app_id: int | None
        try:
            app_id = int(app_id_raw) if app_id_raw is not None else item.app_id
        except (TypeError, ValueError):
            app_id = item.app_id
        return cls(
            item=item,
            language=language,
            board=board,
            query=query_text or None,
            game_name=str(payload.get("game_name") or item.game_name).strip(),
            app_id=app_id,
        )


@dataclass(frozen=True, slots=True)
class SteamNewsNav:
    """Pending back / board navigation for Steam news."""

    action: str
    language: str
    board: SteamNewsBoardKind = SteamNewsBoardKind.UNNAMED
    query: str | None = None

    def as_payload(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "language": self.language,
            "board": self.board.value,
            "query": self.query,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any] | None) -> SteamNewsNav | None:
        if not isinstance(payload, Mapping):
            return None
        action = str(payload.get("action") or "").strip()
        if not action:
            return None
        language = str(payload.get("language") or "uk")
        if language not in {"uk", "en"}:
            language = "uk"
        board_raw = str(payload.get("board") or SteamNewsBoardKind.UNNAMED.value)
        try:
            board = SteamNewsBoardKind(board_raw)
        except ValueError:
            board = SteamNewsBoardKind.UNNAMED
        query = payload.get("query")
        query_text = str(query).strip() if query else None
        return cls(action=action, language=language, board=board, query=query_text or None)
