"""Per-run dependencies for PydanticAI agents. No Telegram objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class SteamNewsToolDeps(Protocol):
    """Official Steam news the reply model may call during a turn."""

    async def as_text(
        self,
        *,
        query: str | None = None,
        language: str = "uk",
        limit: int = 5,
    ) -> str: ...


class StockToolDeps(Protocol):
    """Public MVS-Index reads the reply model may call during a turn."""

    async def as_text(
        self,
        *,
        kind: str | None = None,
        symbol: str | None = None,
        query: str | None = None,
        language: str = "uk",
    ) -> str: ...


@dataclass(slots=True)
class AgentDeps:
    chat_id: int
    user_id: int
    chat_type: str
    language: str
    recalled_context: str = ""
    media: tuple[bytes, ...] = field(default_factory=tuple)
    steam_news: SteamNewsToolDeps | None = None
    stock: StockToolDeps | None = None
