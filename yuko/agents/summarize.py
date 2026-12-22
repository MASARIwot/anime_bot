"""Summarize an important café discussion so later turns can recall it."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.integrations.models import ModelClient, ModelRole
from yuko.services.language import detect_language

_PROMPT = """\
You summarize an important discussion from a café chat.
Keep names, decisions, anime or game titles, plans, and preferences later replies may need.
Write a compact paragraph in the language of the lines. Ukrainian lines stay Ukrainian.
Stay within group PG-17: omit explicit sexual detail and keep café-safe wording.
Do not invent facts. Omit secrets, greetings, and message metadata.
"""


class ChatSummarizer(Protocol):
    async def summarize(self, lines: list[str]) -> str: ...


class PydanticSummarizer:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=str, deps_type=AgentDeps, instructions=_PROMPT)

    async def summarize(self, lines: list[str]) -> str:
        joined = "\n".join(lines[:200])
        language = detect_language(joined) or "uk"
        prompt = "Lines:\n" + joined
        result = await self._models.run(
            self._agent,
            prompt,
            role=ModelRole.CHAT,
            deps=AgentDeps(chat_id=0, user_id=0, chat_type="group", language=language),
        )
        text = str(result.output or "").strip()
        return text[:2000]
