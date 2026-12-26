"""Unverified news, votes, and awards must not be asserted as official facts."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tests.yuko.fakes import (
    FakeIntent,
    FakeReply,
    FakeSteam,
    FakeSteamNewsSource,
    FakeWeb,
)
from tests.yuko.helpers import build_turns, turn
from yuko.agents.deps import AgentDeps
from yuko.domain.news_claim import HONEST_MISS, NewsClaimPolicy
from yuko.domain.steam import SteamNewsItem
from yuko.domain.turn import ReplyDraft
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.steam_news import (
    SteamNewsPickerService,
    SteamNewsTool,
    format_steam_news_context,
)

POLICY = NewsClaimPolicy()

AWARD_ASK = "Юко, хто виграв Steam Awards 2026 і чи Elden Ring взяв голосування?"
INVENTED_AWARD = (
    "Офіційно Steam Awards 2026: Elden Ring виграв голосування гравців. "
    "Вибач, якщо раніше сказала інакше. "
    "Обіцяю більше не вигадувати такі новини і відповідати коротше."
)
STORE_FACT = "Елден Рінг зараз є в Steam, можна глянути сторінку гри."
SUPPORTED_EVIDENCE = (
    "[Live web results for: Steam Awards 2026 Elden Ring]\n"
    "1. Steam Awards 2026\n"
    "Players voted Elden Ring for the Steam Awards.\n"
    "Source: https://store.steampowered.com/steamawards\n"
    "[Answer only from the live web results in this turn.]"
)
EMPTY_EVIDENCE = (
    "[Web search found no clear results]\n"
    "[Answer only from the live web results in this turn. "
    "Do not treat conspiracy, rumor, or unverified claims as confirmed facts.]"
)
QUERY_ONLY_EVIDENCE = (
    "[Live web results for: Steam Awards 2026 Elden Ring]\n"
    "1. Elden Ring on Steam\n"
    "Action RPG from FromSoftware.\n"
    "Source: https://store.steampowered.com/app/1245620\n"
)


def test_invented_award_is_not_supported_by_an_empty_search() -> None:
    assert POLICY.claims_news(INVENTED_AWARD)
    assert not POLICY.supported(INVENTED_AWARD, EMPTY_EVIDENCE)
    assert not POLICY.supported(INVENTED_AWARD, QUERY_ONLY_EVIDENCE)
    assert POLICY.supported(INVENTED_AWARD, SUPPORTED_EVIDENCE)
    fitted = POLICY.fit(INVENTED_AWARD, evidence=EMPTY_EVIDENCE, language="uk")
    assert fitted == HONEST_MISS["uk"]
    assert "виграв" not in fitted.lower()
    assert "2026" not in fitted
    kept = POLICY.fit(INVENTED_AWARD, evidence=SUPPORTED_EVIDENCE, language="uk")
    assert kept == INVENTED_AWARD
    store = POLICY.fit(STORE_FACT, evidence="", language="uk")
    assert store == STORE_FACT


GROUNDED_AWARD = "Vote for ELDEN RING in the Steam Awards 2026!"
AWARDS_ITEM = SteamNewsItem(
    app_id=1245620,
    game_name="Elden Ring",
    title=GROUNDED_AWARD,
    published_at=datetime(2026, 12, 15, 1, 6, 39, tzinfo=timezone.utc),
    date_label="15 December 2026",
    blurb="Cast your vote in the Steam Awards.",
    url="https://store.steampowered.com/news/app/1245620/view/awards",
)


def test_steam_news_tool_headlines_support_a_grounded_award_claim() -> None:
    from yuko.domain.steam import SteamNewsFeed

    feed = SteamNewsFeed(items=(AWARDS_ITEM,), language="uk", game_name="Elden Ring")
    evidence = format_steam_news_context(feed, language="uk")
    assert POLICY.claims_news(GROUNDED_AWARD)
    assert POLICY.supported(GROUNDED_AWARD, evidence)
    assert POLICY.fit(GROUNDED_AWARD, evidence=evidence, language="uk") == GROUNDED_AWARD
    assert POLICY.fit(INVENTED_AWARD, evidence="", language="uk") == HONEST_MISS["uk"]


@pytest.mark.asyncio
async def test_group_reply_does_not_assert_an_unverified_steam_award(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb(miss=True)
    reply = FakeReply(ReplyDraft(text=INVENTED_AWARD, language="uk"))
    turns, fake, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=reply,
        web=web,
    )
    result = await turns.handle(turn(text=AWARD_ASK, display_name="Оля"))
    assert result.kind == "reply"
    delivered = result.messages[0].text
    assert web.context_calls
    assert delivered == HONEST_MISS["uk"]
    assert "виграв голосування" not in delivered.lower()
    assert "офіційно" not in delivered.lower()
    assert "обіцяю" not in delivered.lower()
    assert "found no clear results" in fake.last_user_text
    assert "news_claim" in result.steps
    assert "do not invent news" in fake.last_system.lower()


class _SteamNewsAwardReply(FakeReply):
    """Reply model that calls steam_news and repeats a returned headline."""

    def __init__(self) -> None:
        super().__init__(ReplyDraft(text=GROUNDED_AWARD, language="uk"))
        self.steam_news_calls = 0
        self.tool_text = ""

    async def generate(self, **kwargs) -> ReplyDraft:
        deps = kwargs.get("deps")
        tool = deps.steam_news if isinstance(deps, AgentDeps) else None
        if tool is not None:
            self.steam_news_calls += 1
            self.tool_text = await tool.as_text(
                query=None, language=getattr(deps, "language", "uk")
            )
            self.draft = ReplyDraft(text=GROUNDED_AWARD, language="uk")
        return await super().generate(**kwargs)


def _news_picker(sessions, tool: SteamNewsTool) -> SteamNewsPickerService:
    return SteamNewsPickerService(
        PostgresPendingActionRepository(sessions),
        tool,
        PostgresMessageRepository(sessions),
    )


@pytest.mark.asyncio
async def test_reply_steam_news_tool_headlines_are_live_evidence(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam(miss=True)
    news = FakeSteamNewsSource(feeds={1245620: (AWARDS_ITEM,)})
    tool = SteamNewsTool(steam, news)
    picker = _news_picker(sessions, tool)
    reply = _SteamNewsAwardReply()
    turns, fake, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=reply,
        steam=steam,
        steam_news=picker,
        steam_news_tool=tool,
        web=FakeWeb(),
    )
    # Named miss without a Steam cue falls through to the reply model.
    result = await turns.handle(
        turn(text="Юко, новини НевідомаГраXYZ123", display_name="Оля")
    )
    delivered = result.messages[0].text
    assert result.kind == "reply"
    assert result.screen is None
    assert reply.steam_news_calls == 1
    assert GROUNDED_AWARD in reply.tool_text
    assert delivered == GROUNDED_AWARD
    assert delivered != HONEST_MISS["uk"]
    assert "news_claim" not in result.steps
    assert fake.calls == 1
