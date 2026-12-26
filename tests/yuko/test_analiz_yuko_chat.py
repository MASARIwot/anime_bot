"""«Аналіз юко» stays ordinary chat: no Steam news, no stock digest, no live-results refusal."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeIntent, FakeReply, FakeSteam, FakeSteamNewsSource, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.agents.deps import AgentDeps
from yuko.agents.reply import PydanticReplyAgent
from yuko.domain.news_claim import HONEST_MISS
from yuko.domain.stock import looks_like_stock, parse_stock_payload
from yuko.domain.turn import ReplyDraft
from yuko.integrations.models import ModelClient
from yuko.integrations.steam_news import parse_steam_news_ask
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.persona import PersonaBuilder
from yuko.services.steam_news import SteamNewsPickerService, SteamNewsTool, reply_may_fetch_steam_news
from yuko.services.stickers import StickerCatalog
from yuko.services.stock import StockTool, reply_may_fetch_stock

ORDINARY_CHAT = "Можу розібрати, що ти маєш на увазі."
AWARD_DRAFT = (
    "Офіційно Steam Awards 2026: Elden Ring виграв голосування гравців."
)
DIGEST_DRAFT = (
    "Короткий дайджест: MVS-Index 129,052419 USD, −0,03%."
)

_DIGEST = {
    "as_of": "2026-12-26T00:22:00+00:00",
    "session_date": "2026-12-25",
    "currency": "USD",
    "stale": True,
    "status": "ready",
    "disclaimer": "Demo, not a buy signal.",
    "text": {
        "uk": "MVS-Index 129,052419 USD, −0,03% за сесію 2026-12-25. Демо, не сигнал купувати.",
        "en": "MVS-Index 129.052419 USD, -0.03% on session 2026-12-25. Demo, not a buy signal.",
    },
}


class FakeStockReader:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []
        self._digest = parse_stock_payload(_DIGEST, kind="digest")

    async def prices(self, symbol: str | None = None):
        self.calls.append(("prices", symbol))
        return self._digest

    async def index(self):
        self.calls.append(("index", None))
        return self._digest

    async def digest(self):
        self.calls.append(("digest", None))
        return self._digest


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


class StockEagerReply(FakeReply):
    """Live-shaped reply: fetch the MVS-Index digest when the stock tool is offered."""

    def __init__(self) -> None:
        super().__init__(ReplyDraft(text=ORDINARY_CHAT, language="uk"))
        self.stock_calls = 0

    async def generate(self, **kwargs) -> ReplyDraft:
        deps = kwargs.get("deps")
        tool = deps.stock if isinstance(deps, AgentDeps) else None
        if tool is not None:
            self.stock_calls += 1
            digest = await tool.as_text(kind="digest", language=getattr(deps, "language", "uk"))
            self.draft = ReplyDraft(text=digest or DIGEST_DRAFT, language="uk")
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


def test_analiz_yuko_is_not_a_stock_ask() -> None:
    assert not looks_like_stock("Аналіз юко")
    assert not looks_like_stock("Аналіз Юко")
    assert not reply_may_fetch_stock("Аналіз юко")
    assert not reply_may_fetch_stock("Аналіз Юко")
    assert looks_like_stock("дайджест акцій")
    assert looks_like_stock("щоденний дайджест")
    assert looks_like_stock("яка ціна Netflix")
    assert looks_like_stock("яка ціна сьогодні")
    assert looks_like_stock("який зараз індекс")
    assert looks_like_stock("NFLX")
    assert looks_like_stock("скільки коштує NFLX")
    assert not looks_like_stock("як там DLC")
    assert reply_may_fetch_stock("дайджест акцій")
    assert reply_may_fetch_stock("яка ціна Netflix")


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
@pytest.mark.parametrize("text", ["Аналіз юко", "Аналіз Юко"])
async def test_turn_analiz_yuko_does_not_fetch_stock(sessions, text: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reader = FakeStockReader()
    stock = StockTool(reader)
    reply = StockEagerReply()
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=reply,
        stock_tool=stock,
        web=FakeWeb(),
    )
    result = await turns.handle(turn(text=text, display_name="Оля"))
    delivered = result.messages[0].text
    assert result.kind == "reply"
    assert reply.calls == 1
    assert reply.stock_calls == 0
    assert reader.calls == []
    assert reply.last_deps is not None
    assert reply.last_deps.stock is None
    assert delivered == ORDINARY_CHAT
    assert "MVS-Index" not in delivered
    assert "дайджест" not in delivered.lower()
    assert delivered != HONEST_MISS["uk"]
    assert HONEST_MISS["uk"] not in delivered
    assert "stock" not in reply.last_system
    assert "call the stock tool" not in reply.last_system.lower()
    assert "MVS-Index" not in reply.last_user_text


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["Аналіз юко", "Аналіз Юко"])
async def test_turn_analiz_yuko_stays_chat_when_classifier_says_stock(sessions, text: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reader = FakeStockReader()
    stock = StockTool(reader)
    reply = StockEagerReply()
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="stock", query="digest"),
        reply=reply,
        stock_tool=stock,
        web=FakeWeb(),
    )
    result = await turns.handle(turn(text=text, display_name="Оля"))
    delivered = result.messages[0].text
    assert result.kind == "reply"
    assert reply.stock_calls == 0
    assert reader.calls == []
    assert reply.last_deps is not None
    assert reply.last_deps.stock is None
    assert delivered == ORDINARY_CHAT
    assert "MVS-Index" not in delivered
    assert delivered != HONEST_MISS["uk"]
    assert "MVS-Index" not in reply.last_user_text
    assert "stock" not in reply.last_system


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
    stock_shown = await agent.offered_tool_names(
        AgentDeps(
            chat_id=7,
            user_id=7,
            chat_type="supergroup",
            language="uk",
            stock=StockTool(FakeStockReader()),
        )
    )
    assert "steam_news" not in hidden
    assert "stock" not in hidden
    assert "steam_news" in shown
    assert "stock" in stock_shown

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
    stocks = await builder.build(
        chat_type="supergroup",
        language="uk",
        vibe=None,
        context="(none)",
        stock=True,
    )
    assert "steam_news" not in ordinary
    assert "call the steam_news tool" not in ordinary.lower()
    assert "steam_news" in news
    assert "Call steam_news only when" in news
    assert "stock tool" not in ordinary.lower()
    assert "MVS-Index" not in ordinary
    assert "stock tool" in stocks.lower()
    assert "Call stock only when" in stocks
