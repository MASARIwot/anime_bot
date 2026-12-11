"""Per-run dependencies for PydanticAI agents. No Telegram objects."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AgentDeps:
    chat_id: int
    user_id: int
    chat_type: str
    language: str
    recalled_context: str = ""
    media: tuple[bytes, ...] = field(default_factory=tuple)
