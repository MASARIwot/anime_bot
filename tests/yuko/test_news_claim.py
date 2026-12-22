"""Unverified news, votes, and awards must not be asserted as official facts."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.news_claim import HONEST_MISS, NewsClaimPolicy
from yuko.domain.turn import ReplyDraft
from yuko.repositories.users import PostgresUserRepository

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
