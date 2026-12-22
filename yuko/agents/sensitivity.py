"""Fact sensitivity check when the reply does not already mark it."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import SensitivityOutput
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
Decide whether a remembered fact is ordinary, sensitive, or uncertain.
Ordinary: café preference, favourite anime, display name, usual drink.
Sensitive: health, finances, relationships, location, private identity details.
Uncertain: unclear whether the person meant it as a lasting fact, or a correction.
"""


class SensitivityChecker(Protocol):
    async def classify(self, *, key: str, value: str, deps: AgentDeps) -> str: ...


class PydanticSensitivityAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=SensitivityOutput, deps_type=AgentDeps, instructions=_PROMPT)

    async def classify(self, *, key: str, value: str, deps: AgentDeps) -> str:
        result = await self._models.run(
            self._agent,
            f"key: {key}\nvalue: {value}",
            role=ModelRole.CLASSIFY,
            deps=deps,
        )
        return result.output.sensitivity
