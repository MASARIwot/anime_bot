"""Draft a native poll question and options from recent chat."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import PollDraftOutput
from yuko.domain.poll import PollDraft, normalize_draft
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
You draft a native Telegram poll from the recent café chat.
Write the question and every option in Ukrainian unless the recent chat is clearly English.
Use 2 to 6 short options taken from what people just discussed.
Do not invent unrelated titles.
Keep the question under 300 characters and each option under 100 characters.
If the user is correcting a draft, apply that correction.
"""


class PollDrafter(Protocol):
    async def draft(
        self,
        *,
        ask: str,
        context: str,
        language: str,
        deps: AgentDeps,
        correction: str | None = None,
        current: PollDraft | None = None,
    ) -> PollDraft | None: ...


class PydanticPollDrafter:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=PollDraftOutput, deps_type=AgentDeps, instructions=_PROMPT)

    async def draft(
        self,
        *,
        ask: str,
        context: str,
        language: str,
        deps: AgentDeps,
        correction: str | None = None,
        current: PollDraft | None = None,
    ) -> PollDraft | None:
        parts = [
            f"Language: {language}",
            f"Recent chat:\n{context or '(empty)'}",
            f"Ask: {ask}",
        ]
        if current is not None:
            parts.append(f"Current question: {current.question}")
            parts.append("Current options: " + " | ".join(current.options))
        if correction:
            parts.append(f"Correction: {correction}")
        result = await self._agent.run(
            "\n\n".join(parts),
            model=self._models.model_for(ModelRole.CLASSIFY),
            deps=deps,
        )
        output = result.output
        return normalize_draft(output.question, tuple(output.options), language=language)
