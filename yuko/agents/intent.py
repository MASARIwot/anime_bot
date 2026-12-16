"""Intent classification on the classify model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import IntentOutput
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
Classify the latest message in Ukrainian or English.
Use recent context to resolve follow-ups.
intent is one of:
- anime_airing: asking what is currently airing
- anime_search: asking about a specific anime; query is the English or romaji title
- game_search: asking about a game franchise entity (character, weapon, …), especially Genshin Impact; query is the English entity name
- web_search: asking to search, find news, or get current info not about one anime title or game entity
- watch_create: asking to watch, follow, or periodically check a subject later
- none: casual chat, coffee, opinions
Set ambiguous when the subject is unclear.
"""


@dataclass(frozen=True, slots=True)
class IntentResult:
    intent: str
    query: str | None = None
    ambiguous: bool = False


class IntentClassifier(Protocol):
    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> IntentResult: ...


class PydanticIntentAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=IntentOutput, deps_type=AgentDeps, instructions=_PROMPT)

    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> IntentResult:
        prompt = f"{context}\n\nLatest message: {text}".strip()
        result = await self._agent.run(
            prompt,
            model=self._models.model_for(ModelRole.CLASSIFY),
            deps=deps,
        )
        output = result.output
        query = (output.query or "").strip() or None
        return IntentResult(intent=output.intent, query=query, ambiguous=output.ambiguous)
