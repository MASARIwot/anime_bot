"""Report triage on the classify model. Skipped for opted-out authors."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import TriageOutput
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
You review one reported Telegram message from a Ukrainian or English adult anime café.
Tone of the room is light and funny; mild teasing, swearing-as-filler, and flirty
PG-13 banter are normal — do not treat them as high severity.
Hard line for real spam, abuse, harassment, threats, and bot-like flooding.
Return a verdict, severity, a short summary, a suggested staff action, and a
blocklist keyword only when a specific word or short phrase should be blocked.
Prefer dismiss for café ribbing; warn / blocklist only when harm is clear.
Do not repeat surrounding conversation. The summary stays short.
"""


class ReportTriage(Protocol):
    async def classify(self, *, text: str, reason: str, deps: AgentDeps) -> dict[str, Any]: ...


class PydanticTriageAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=TriageOutput, deps_type=AgentDeps, instructions=_PROMPT)

    async def classify(self, *, text: str, reason: str, deps: AgentDeps) -> dict[str, Any]:
        prompt = f"Reporter reason: {reason or 'none'}\n\nReported message:\n{text}"
        result = await self._models.run(
            self._agent,
            prompt,
            role=ModelRole.CLASSIFY,
            deps=deps,
        )
        output = result.output
        keyword = (output.keyword or "").strip() or None
        return {
            "verdict": output.verdict,
            "severity": output.severity,
            "summary": output.summary,
            "suggested_action": output.suggested_action,
            "keyword": keyword,
        }
