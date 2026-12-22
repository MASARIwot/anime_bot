"""Vibe classification on the classify model."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import VibeOutput
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
You classify the mood of a Ukrainian or English café chat.
Return the single vibe that best fits the latest message and recent context.
"""


class VibeClassifier(Protocol):
    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> str: ...


class PydanticVibeAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=VibeOutput, deps_type=AgentDeps, instructions=_PROMPT)

    async def classify(self, *, text: str, context: str, deps: AgentDeps) -> str:
        prompt = f"{context}\n\nLatest message: {text}".strip()
        result = await self._models.run(
            self._agent,
            prompt,
            role=ModelRole.CLASSIFY,
            deps=deps,
        )
        return result.output.vibe
