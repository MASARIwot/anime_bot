"""Draft a native poll question and options from the user's ask."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import PollDraftOutput
from yuko.domain.poll import PollDraft, normalize_draft
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
You draft a native Telegram poll from the user's Ask.
The Ask is the source of truth. Follow that request even when recent café chat
talks about something else.
Write the question and every option in Ukrainian unless the Ask is clearly English.
Use 2 to 6 short options that answer the Ask.
If the Ask names a topic, people, franchise, or question, draft that poll.
Examples: Genshin Impact characters stay Genshin characters; Warhammer Primarchs
stay Primarchs. Do not replace a named Ask with unrelated recent titles such as
Frieren or Аптекарка.
Use recent chat only when the Ask has no topic, for example a bare
«зроби опитування» or «що дивимось сьогодні».
Do not invent titles unrelated to the Ask.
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
            f"Ask: {ask}",
            f"Recent chat:\n{context or '(empty)'}",
        ]
        if current is not None:
            parts.append(f"Current question: {current.question}")
            parts.append("Current options: " + " | ".join(current.options))
        if correction:
            parts.append(f"Correction: {correction}")
        result = await self._models.run(
            self._agent,
            "\n\n".join(parts),
            role=ModelRole.CLASSIFY,
            deps=deps,
        )
        output = result.output
        return normalize_draft(output.question, tuple(output.options), language=language)
