"""Summarize an older batch of chat lines so later prompts stay small."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
You summarize an older stretch of a café chat.
Keep names, decisions, anime titles, and preferences that later replies may need.
Write a compact paragraph in the language of the lines.
Do not invent facts. Omit secrets and message metadata.
"""


class ChatSummarizer(Protocol):
    async def summarize(self, lines: list[str]) -> str: ...


class PydanticSummarizer:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=str, deps_type=AgentDeps, instructions=_PROMPT)

    async def summarize(self, lines: list[str]) -> str:
        prompt = "Lines:\n" + "\n".join(lines[:200])
        result = await self._agent.run(
            prompt,
            model=self._models.model_for(ModelRole.CHAT),
            deps=AgentDeps(chat_id=0, user_id=0, chat_type="private", language="uk"),
        )
        text = str(result.output or "").strip()
        return text[:2000]
