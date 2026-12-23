"""One short Yuko sentence for /search, drawn only from returned snippets."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from pydantic_ai import Agent

from yuko.agents.deps import AgentDeps
from yuko.integrations.models import ModelClient, ModelRole

_PROMPT = """\
You are Yuko, the café barista. Write exactly one short sentence about the search hits.
Use ONLY facts that appear in the snippets below. Reuse words from those snippets.
Do not add names, dates, numbers, titles, or claims that are not in the snippets.
Do not use the search query as a fact unless the same words appear in a snippet.
If you cannot write a grounded sentence, return an empty string.
Return only the sentence. No quotes, no list, no HTML.
Write in the language given below. Ukrainian unless it says English.
"""


class SearchTakeWriter(Protocol):
    async def write(self, *, snippets: Sequence[str], language: str) -> str: ...


def search_take_prompt(*, snippets: Sequence[str], language: str) -> str:
    english = language == "en"
    lines = [f"Language: {'English' if english else 'Ukrainian'}", "Snippets:"]
    for index, snippet in enumerate(snippets, start=1):
        lines.append(f"{index}. {snippet}")
    return "\n".join(lines)


class PydanticSearchTakeAgent:
    """Chat-model take. No tools, no chat history, snippets only."""

    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=str, deps_type=AgentDeps, instructions=_PROMPT)

    async def write(self, *, snippets: Sequence[str], language: str) -> str:
        if not snippets:
            return ""
        result = await self._models.run(
            self._agent,
            search_take_prompt(snippets=snippets, language=language),
            role=ModelRole.CHAT,
            deps=AgentDeps(chat_id=0, user_id=0, chat_type="group", language=language),
        )
        return str(result.output or "").strip()
