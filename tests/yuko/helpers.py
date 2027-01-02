from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from yuko.domain.turn import TurnRequest
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.summaries import PostgresSummaryRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.memory import MemoryService
from yuko.services.persona import PersonaBuilder
from yuko.services.privacy import PrivacyService
from yuko.services.recall import RecallService
from yuko.services.stickers import StickerCatalog
from yuko.services.turn import TurnService
from yuko.integrations.franchise import CatalogRegistry
from tests.yuko.fakes import (
    FakeAnime,
    FakeEmbedder,
    FakeGenshinCatalog,
    FakeIntent,
    FakeSteam,
    FakeReply,
    FakeSensitivity,
    FakeVibe,
    FakeWeb,
)


async def build_turns(
    sessions,
    *,
    reply: FakeReply | None = None,
    intent: FakeIntent | None = None,
    catalogs: CatalogRegistry | None = None,
    anime: FakeAnime | None = None,
    melvoice_channel=None,
    web: FakeWeb | None = None,
    steam: FakeSteam | None = None,
    steam_news=None,
    steam_news_tool=None,
    stock_tool=None,
    gaps=None,
    work=None,
) -> tuple[TurnService, FakeReply, FakeIntent, FakeVibe]:
    users = PostgresUserRepository(sessions)
    messages = PostgresMessageRepository(sessions)
    facts = PostgresFactRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    moderation = PostgresModerationRepository(sessions)
    await moderation.seed_defaults_if_empty()
    stickers = StickerCatalog.load()
    reply_agent = reply or FakeReply()
    intent_agent = intent or FakeIntent()
    vibe = FakeVibe()
    turns = TurnService(
        messages=messages,
        users=users,
        moderation=moderation,
        pending=pending,
        privacy=PrivacyService(users),
        recall=RecallService(messages, facts, summaries=PostgresSummaryRepository(sessions), users=users),
        memory=MemoryService(facts, pending, FakeSensitivity()),
        persona=PersonaBuilder(PostgresPromptRuleRepository(sessions), PostgresMenuRepository(sessions), stickers),
        stickers=stickers,
        vibe=vibe,
        intent=intent_agent,
        reply=reply_agent,
        anime=anime if anime is not None else FakeAnime(),
        melvoice_channel=melvoice_channel,
        catalogs=catalogs if catalogs is not None else CatalogRegistry((FakeGenshinCatalog(),)),
        steam=steam,
        steam_news=steam_news,
        steam_news_tool=steam_news_tool,
        stock_tool=stock_tool,
        gaps=gaps,
        web=web if web is not None else FakeWeb(),
        embedder=FakeEmbedder(),
        work=work,
    )
    return turns, reply_agent, intent_agent, vibe


def turn(**overrides) -> TurnRequest:
    base = dict(
        chat_id=-100,
        user_id=7,
        chat_type="supergroup",
        thread_id=0,
        text="Юко, привіт",
        telegram_message_id=10,
        display_name="Оля",
        language_code="uk",
        bot_id=99,
        bot_username="yuko_bot",
    )
    base.update(overrides)
    return TurnRequest(**base)


def stepping_clock(
    step: timedelta = timedelta(minutes=3),
    start: datetime = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc),
) -> Callable[[], datetime]:
    """A clock that moves ``step`` forward on every read, past the tarot repeat window."""
    current = [start]

    def tick() -> datetime:
        current[0] += step
        return current[0]

    return tick
