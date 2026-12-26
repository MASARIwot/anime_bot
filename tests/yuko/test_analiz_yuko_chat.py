"""«Аналіз юко» stays ordinary chat: no Steam news fetch, no live-results refusal (#201)."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeIntent, FakeReply, FakeSteam, FakeSteamNewsSource, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.agents.deps import AgentDeps
from yuko.agents.reply import PydanticReplyAgent
from yuko.domain.news_claim import HONEST_MISS
from yuko.domain.turn import ReplyDraft
from yuko.integrations.models import ModelClient
from yuko.integrations.steam_news import parse_steam_news_ask
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.persona import PersonaBuilder
from yuko.services.steam_news import SteamNewsPickerService, SteamNewsTool, reply_may_fetch_steam_news
from yuko.services.stickers import StickerCatalog

ORDINARY_CHAT = "Можу розібрати, що ти маєш на увазі."
AWARD_DRAFT = (
    "Офіційно Steam Awards 2026: Elden Ring виграв голосування гравців."
)


class SteamNewsEagerReply(FakeReply):
    """Live-shaped reply: fetch the unnamed Steam board when the tool is offered."""

    def __init__(self) -> None:
        super().__init__(ReplyDraft(text=ORDINARY_CHAT, language="uk"))
        self.steam_news_calls = 0

    async def generate(self, **kwargs) -> ReplyDraft:
        deps = kwargs.get("deps")
        tool = deps.steam_news if isinstance(deps, AgentDeps) else None
        if tool is not None:
            self.steam_news_calls += 1
            await tool.as_text(query=None, language=getattr(deps, "language", "uk"))
            self.draft = ReplyDraft(text=AWARD_DRAFT, language="uk")
        else:
            self.draft = ReplyDraft(text=ORDINARY_CHAT, language="uk")
        return await super().generate(**kwargs)


def _picker(sessions, tool: SteamNewsTool) -> SteamNewsPickerService:
    from yuko.repositories.messages import PostgresMessageRepository
    from yuko.repositories.pending_actions import PostgresPendingActionRepository

    return SteamNewsPickerService(
        PostgresPendingActionRepository(sessions),
        tool,
        PostgresMessageRepository(sessions),
    )


def test_analiz_yuko_is_not_a_steam_news_ask() -> None:
    assert parse_steam_news_ask("Аналіз юко") is None
    assert parse_steam_news_ask("Аналіз Юко") is None
    assert not reply_may_fetch_steam_news("Аналіз юко")
    assert not reply_may_fetch_steam_news("Аналіз Юко")
    assert reply_may_fetch_steam_news("новини Steam")


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["Аналіз юко", "Аналіз Юко"])
async def test_turn_analiz_yuko_stays_ordinary_chat(sessions, text: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(FakeSteam(), news)
    picker = _picker(sessions, tool)
    reply = SteamNewsEagerReply()
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=reply,
        steam=FakeSteam(),
        steam_news=picker,
        steam_news_tool=tool,
        web=FakeWeb(),
    )
    result = await turns.handle(turn(text=text, display_name="Оля"))
    assert result.kind == "reply"
    delivered = result.messages[0].text
    assert reply.calls == 1
    assert reply.steam_news_calls == 0
    assert reply.last_deps is not None
    assert reply.last_deps.steam_news is None
    assert news.seed_calls == []
    assert news.app_calls == []
    assert delivered != HONEST_MISS["uk"]
    assert HONEST_MISS["uk"] not in delivered
    assert delivered == ORDINARY_CHAT
    assert result.screen is None
    assert "news_claim" not in result.steps
    assert "steam_news" not in reply.last_system
    assert "Новини Steam зараз недоступні" not in delivered


@pytest.mark.asyncio
async def test_turn_analiz_yuko_stays_chat_when_classifier_says_steam_news(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(FakeSteam(), news)
    picker = _picker(sessions, tool)
    reply = SteamNewsEagerReply()
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="steam_news"),
        reply=reply,
        steam=FakeSteam(),
        steam_news=picker,
        steam_news_tool=tool,
        web=FakeWeb(),
    )
    result = await turns.handle(turn(text="Аналіз юко", display_name="Оля"))
    delivered = result.messages[0].text
    assert result.screen is None
    assert reply.steam_news_calls == 0
    assert news.seed_calls == []
    assert news.app_calls == []
    assert delivered == ORDINARY_CHAT
    assert delivered != HONEST_MISS["uk"]
    assert "steam_news" not in reply.last_system
    assert "Новини Steam зараз недоступні" not in delivered


@pytest.mark.asyncio
async def test_ordinary_chat_hides_steam_news_tool_and_persona(sessions, settings) -> None:
    agent = PydanticReplyAgent(ModelClient(settings))
    hidden = await agent.offered_tool_names(
        AgentDeps(chat_id=7, user_id=7, chat_type="supergroup", language="uk")
    )
    shown = await agent.offered_tool_names(
        AgentDeps(
            chat_id=7,
            user_id=7,
            chat_type="supergroup",
            language="uk",
            steam_news=SteamNewsTool(FakeSteam(), FakeSteamNewsSource()),
        )
    )
    assert "steam_news" not in hidden
    assert "stock" in hidden
    assert "steam_news" in shown

    builder = PersonaBuilder(
        PostgresPromptRuleRepository(sessions),
        PostgresMenuRepository(sessions),
        StickerCatalog.load(),
    )
    ordinary = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe=None,
        context="(none)",
    )
    news = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe=None,
        context="(none)",
        steam_news=True,
    )
    assert "steam_news" not in ordinary
    assert "call the steam_news tool" not in ordinary.lower()
    assert "steam_news" in news
    assert "Call steam_news only when" in news
