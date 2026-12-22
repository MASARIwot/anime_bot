"""Reply agent on the chat model. Steam news is the one registered tool."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent, BinaryContent, RunContext

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import ReplyOutput
from yuko.domain.turn import RememberCandidate, ReplyDraft
from yuko.integrations.models import ModelClient, ModelRole

_STEAM_NEWS_GUIDE = (
    "If the user asks for Steam news, what is new in games, or news about a named Steam game, "
    "call the steam_news tool. Pass the game name when they named one; omit it for the general board. "
    "Use only the headlines the tool returns. If the feed is empty, missing, or English-only, say so. "
    "Do not invent posts."
)


class ReplyGenerator(Protocol):
    async def generate(
        self,
        *,
        system: str,
        user_text: str,
        deps: AgentDeps,
        images: tuple[bytes, ...] = (),
        image_mime: str = "image/jpeg",
    ) -> ReplyDraft: ...


def _draft(output: ReplyOutput) -> ReplyDraft:
    remember = tuple(
        RememberCandidate(key=item.key, value=item.value, sensitivity=item.sensitivity)
        for item in output.remember
        if item.key and item.value
    )
    language = output.language if output.language in {"uk", "en"} else "uk"
    return ReplyDraft(
        text=output.text or "",
        sticker=output.sticker,
        remember=remember,
        anime_image=output.anime_image,
        language=language,
    )


class PydanticReplyAgent:
    def __init__(self, models: ModelClient) -> None:
        self._models = models
        self._agent = Agent(output_type=ReplyOutput, deps_type=AgentDeps)
        self._register_steam_news_tool()

    def _register_steam_news_tool(self) -> None:
        @self._agent.tool
        async def steam_news(ctx: RunContext[AgentDeps], game: str | None = None) -> str:
            """Official Steam store news. Pass a game name, or omit it for what is new in games."""
            tool = ctx.deps.steam_news
            language = ctx.deps.language if ctx.deps.language in {"uk", "en"} else "uk"
            if tool is None:
                if language == "en":
                    return (
                        "Steam news is unavailable right now. "
                        "Say you could not fetch official posts. Do not invent headlines."
                    )
                return (
                    "Новини Steam зараз недоступні. "
                    "Скажи, що офіційні пости не вдалося отримати. Не вигадуй заголовки."
                )
            return await tool.as_text(query=game, language=language)

    def registered_tool_names(self) -> tuple[str, ...]:
        toolset = getattr(self._agent, "_function_toolset", None)
        tools = getattr(toolset, "tools", None)
        if isinstance(tools, dict):
            return tuple(tools)
        return ("steam_news",)

    async def generate(
        self,
        *,
        system: str,
        user_text: str,
        deps: AgentDeps,
        images: tuple[bytes, ...] = (),
        image_mime: str = "image/jpeg",
    ) -> ReplyDraft:
        prompt: str | list[object]
        if images:
            parts: list[object] = [user_text]
            for image in images:
                parts.append(BinaryContent(data=image, media_type=image_mime or "image/jpeg"))
            prompt = parts
        else:
            prompt = user_text
        instructions = system
        if deps.steam_news is not None:
            instructions = f"{system}\n{_STEAM_NEWS_GUIDE}"
        result = await self._models.run(
            self._agent,
            prompt,
            role=ModelRole.CHAT,
            deps=deps,
            instructions=instructions,
        )
        return _draft(result.output)
