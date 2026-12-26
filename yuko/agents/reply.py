"""Reply agent on the chat model. Steam news and MVS-Index are the registered tools."""

from __future__ import annotations

from typing import Protocol

from pydantic_ai import Agent, BinaryContent, RunContext
from pydantic_ai.tools import ToolDefinition

from yuko.agents.deps import AgentDeps
from yuko.agents.outputs import ReplyOutput
from yuko.domain.turn import RememberCandidate, ReplyDraft
from yuko.integrations.models import ModelClient, ModelRole

_STEAM_NEWS_GUIDE = (
    "If the user asks for Steam news, what is new in games, or news about a named Steam game, "
    "call the steam_news tool. Pass the game name when they named one; omit it for the general board. "
    "Use only the headlines the tool returns. If the feed is empty, missing, or English-only, say so. "
    "Do not invent posts. A line about Yuko herself, including «Аналіз юко», stays ordinary "
    "conversation and leaves the unnamed Steam board unfetched."
)
_STOCK_GUIDE = (
    "If the user asks for an anime or game stock price, a ticker, the MVS-Index, or the daily stock digest, "
    "call the stock tool. kind is prices, index, or digest. Pass symbol for one ticker. "
    "Use only the stored facts the tool returns, including as_of, session date, currency, and the stale flag. "
    "A mixed ticker list may have a null envelope currency. Keep the demo wording. "
    "This is not a buy signal. If the tool says the data is unavailable, say that briefly. "
    "Do not invent prices. A line about Yuko herself, including «Аналіз юко», stays ordinary "
    "conversation and leaves MVS-Index unfetched."
)


def _offer_stock_tool(
    ctx: RunContext[AgentDeps], tool_def: ToolDefinition
) -> ToolDefinition | None:
    """Hide stock unless this turn actually offered the tool."""
    if ctx.deps.stock is None:
        return None
    return tool_def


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


def _offer_steam_news_tool(
    ctx: RunContext[AgentDeps], tool_def: ToolDefinition
) -> ToolDefinition | None:
    """Hide steam_news unless this turn actually offered the tool."""
    if ctx.deps.steam_news is None:
        return None
    return tool_def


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
        self._register_stock_tool()

    def _register_steam_news_tool(self) -> None:
        @self._agent.tool(prepare=_offer_steam_news_tool)
        async def steam_news(ctx: RunContext[AgentDeps], game: str | None = None) -> str:
            """Official Steam store news. Pass a game name, or omit it for what is new in games."""
            tool = ctx.deps.steam_news
            language = ctx.deps.language if ctx.deps.language in {"uk", "en"} else "uk"
            if tool is None:
                if language == "en":
                    return (
                        "This turn is ordinary chat. Do not mention Steam news. "
                        "Answer the user's line."
                    )
                return (
                    "Цей хід — звичайна розмова. Не згадуй новини Steam. "
                    "Відповідай на рядок людини."
                )
            return await tool.as_text(query=game, language=language)

    def _register_stock_tool(self) -> None:
        @self._agent.tool(prepare=_offer_stock_tool)
        async def stock(
            ctx: RunContext[AgentDeps],
            kind: str | None = None,
            symbol: str | None = None,
        ) -> str:
            """Stored MVS-Index prices, index, or daily digest. kind is prices, index, or digest."""
            tool = ctx.deps.stock
            language = ctx.deps.language if ctx.deps.language in {"uk", "en"} else "uk"
            if tool is None:
                if language == "en":
                    return (
                        "This turn is ordinary chat. Do not mention MVS-Index or invent prices. "
                        "Answer the user's line."
                    )
                return (
                    "Цей хід — звичайна розмова. Не згадуй MVS-Index і не вигадуй ціни. "
                    "Відповідай на рядок людини."
                )
            return await tool.as_text(kind=kind, symbol=symbol, language=language)

    def registered_tool_names(self) -> tuple[str, ...]:
        toolset = getattr(self._agent, "_function_toolset", None)
        tools = getattr(toolset, "tools", None)
        if isinstance(tools, dict):
            return tuple(tools)
        return ("steam_news", "stock")

    async def offered_tool_names(self, deps: AgentDeps) -> tuple[str, ...]:
        """Tools the reply model can see for this turn."""
        from pydantic_ai.models.test import TestModel
        from pydantic_ai.usage import RunUsage

        ctx = RunContext(
            deps=deps,
            model=TestModel(),
            usage=RunUsage(),
            prompt="",
            messages=[],
        )
        toolset = getattr(self._agent, "_function_toolset", None)
        if toolset is None:
            return self.registered_tool_names()
        tools = await toolset.get_tools(ctx)
        return tuple(tools)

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
            instructions = f"{instructions}\n{_STEAM_NEWS_GUIDE}"
        if deps.stock is not None:
            instructions = f"{instructions}\n{_STOCK_GUIDE}"
        result = await self._models.run(
            self._agent,
            prompt,
            role=ModelRole.CHAT,
            deps=deps,
            instructions=instructions,
        )
        return _draft(result.output)
