"""Research specialist for scheduled watch jobs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import ResearchOutput
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
You prepare a short research report for a recurring watch task.
Use only the supplied lookup results. Do not invent sources.
Write in the requested language.
title is a short heading. findings is the report body.
sources lists URLs or source names that appear in the lookup results.
changed is false when the findings match the previous report and nothing new appeared.
When the audience is a group, keep the wording mild, short, and roughly PG-13.
Mild fanservice mentions and official promo art are fine; do not include extreme porn or explicit sexual detail.
"""


@dataclass(frozen=True, slots=True)
class ResearchReport:
    title: str
    findings: str
    sources: tuple[str, ...] = ()
    language: str = "uk"
    changed: bool = True


class ResearchReporter(Protocol):
    async def research(
        self,
        *,
        subject: str,
        query: str,
        subject_kind: str,
        language: str,
        context: str,
        previous_summary: str | None,
        public: bool,
        deps: AgentDeps,
    ) -> ResearchReport: ...


class PydanticResearchAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=ResearchOutput, deps_type=AgentDeps, instructions=_PROMPT)

    async def research(
        self,
        *,
        subject: str,
        query: str,
        subject_kind: str,
        language: str,
        context: str,
        previous_summary: str | None,
        public: bool,
        deps: AgentDeps,
    ) -> ResearchReport:
        audience = "group" if public else "private"
        prompt = (
            f"Language: {language}\n"
            f"Audience: {audience}\n"
            f"Subject kind: {subject_kind}\n"
            f"Subject: {subject}\n"
            f"Query: {query}\n"
            f"Previous report:\n{previous_summary or '(none)'}\n\n"
            f"Lookup results:\n{context or '(none)'}"
        )
        result = await self._models.run(
            self._agent,
            prompt,
            role=ModelRole.CHAT,
            deps=deps,
        )
        output = result.output
        report_language = output.language if output.language in {"uk", "en"} else language
        return ResearchReport(
            title=(output.title or subject).strip(),
            findings=(output.findings or "").strip(),
            sources=tuple(item.strip() for item in output.sources if item and item.strip()),
            language=report_language if report_language in {"uk", "en"} else "uk",
            changed=bool(output.changed),
        )
