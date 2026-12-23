"""«Розкидай по вірогідностям» right after a spread deals cards, never war odds (#166).

Live on 66d6374: after «Юко розкинь таро що очікувати наступного тижня в
Україні», the asker wrote «Оооо правильно розумієш, а тепер розкидай по
вірогідностям що буде далі». No tarot noun, so nothing dealt; the reply model
answered «приблизно 50% — затяжна війна…, 25% — тимчасове послаблення…, 25% —
помітне загострення.» The asker had to say «Нє, розкинь таро і дай аналіз
вірогідностей».
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

from tests.yuko.test_taro_command import _feed, _message, bot  # noqa: F401
from tests.yuko.test_tarot_analysis import (
    CARDS,
    GOOD_ANALYSIS,
    GROUP,
    LIVE_ASK,
    LIVE_DEAL,
    _sent_photo_id,
    _wire_spread_bot,
)
from tests.yuko.test_tarot_follow_up import _reply_to_bot_photo
from yuko.data.tarot import FULL_DECK
from yuko.domain.forecast import ForecastOddsPolicy, asks_for_odds
from yuko.domain.tarot import (
    FOLLOW_UP_DEAL_WINDOW,
    TAROT_SPREAD_KIND,
    parse_tarot_follow_up_deal,
    parse_tarot_spread_ask,
    tarot_question,
)
from yuko.domain.text_limits import CAPTION_LIMIT, HtmlSplitter
from yuko.domain.turn import ReplyDraft
from yuko.domain.watch import PendingAction
from yuko.i18n import en, uk
from yuko.services.tarot import TarotSpreadService
from yuko.services.tarot_analysis import TarotAnalysisGuard
from yuko.services.tarot_reader import MOOD_LINE_UK, ODDS_LINE_EN, ODDS_LINE_UK, TarotReader
from yuko.telegram.handlers import messages

LIVE_FOLLOW_UP = "Оооо правильно розумієш, а тепер розкидай по вірогідностям що буде далі"
LIVE_RETRY = "Нє, розкинь таро і дай аналіз вірогідностей"
LIVE_ODDS_REPLY = (
    "приблизно 50% — затяжна війна без різких змін, 25% — тимчасове послаблення, "
    "25% — помітне загострення."
)
_PERCENT = re.compile(r"\d+\s*%")


# --- Parsing -------------------------------------------------------------------------


def test_the_live_follow_up_is_a_deal_only_on_the_follow_up_path() -> None:
    assert parse_tarot_spread_ask(LIVE_FOLLOW_UP) is None
    ask = parse_tarot_follow_up_deal(LIVE_FOLLOW_UP)
    assert ask is not None
    assert ask.count == 3
    assert ask.odds


def test_the_live_retry_deals_and_carries_the_odds_ask() -> None:
    ask = parse_tarot_spread_ask(LIVE_RETRY)
    assert ask is not None and ask.odds
    assert not parse_tarot_spread_ask(LIVE_ASK).odds


@pytest.mark.parametrize(
    "text",
    [
        "а тепер розкидай",
        "Юко, розкинь ще",
        "розкидай, що буде на тиждень",
        "розкинь на любов",
        "погадай ще раз",
        "витягни одну",
        "deal again",
        "draw another one",
    ],
)
def test_bare_deal_verbs_count_after_a_spread(text: str) -> None:
    assert parse_tarot_follow_up_deal(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "не розкидай, і так ясно",
        "який розклад автобусів на завтра",
        "він розкидає речі по кімнаті",
        "дякую, дуже влучно",
        "що таке розклади таро взагалі",
        "розкинь опитування",
        "розкидай картинки",
        "розклади все по поличках",
        "deal with it",
    ],
)
def test_other_lines_are_not_a_follow_up_deal(text: str) -> None:
    assert parse_tarot_follow_up_deal(text) is None


@pytest.mark.parametrize(
    ("text", "odds"),
    [
        ("розкидай по вірогідностям", True),
        ("які шанси, що буде краще?", True),
        ("а ймовірність яка?", True),
        ("what are the odds", True),
        ("що буде далі", False),
    ],
)
def test_odds_asks(text: str, odds: bool) -> None:
    assert asks_for_odds(text) is odds


# --- The odds policy -------------------------------------------------------------------


def test_the_live_war_percentages_are_blocked_with_or_without_a_spread() -> None:
    policy = ForecastOddsPolicy()
    assert policy.blocks(ask=LIVE_FOLLOW_UP, reply=LIVE_ODDS_REPLY)
    assert policy.blocks(ask="які шанси на перемир'я?", reply="Десь 30 відсотків, я б сказала.")
    assert policy.blocks(ask="what are the odds", reply="Maybe 40% the war ends", tarot_context=False)


def test_tarot_odds_are_blocked_even_without_war_words() -> None:
    policy = ForecastOddsPolicy()
    reply = "Карти кажуть: 70% що все налагодиться."
    assert policy.blocks(ask="які шанси що далі буде краще?", reply=reply, tarot_context=True)
    assert not policy.blocks(ask="які шанси що далі буде краще?", reply=reply, tarot_context=False)


@pytest.mark.parametrize(
    ("ask", "reply"),
    [
        ("як там MVS-Index?", "MVS-Index +2.3% за сесію, демо-дані, не сигнал до купівлі."),
        ("який рейтинг у Frieren?", "На AniList у Frieren 91%, дуже тепло приймають."),
        ("що думаєш про війну в аніме Gundam?", "Gundam чесно показує ціну війни."),
    ],
)
def test_ordinary_percentages_and_war_talk_pass(ask: str, reply: str) -> None:
    assert not ForecastOddsPolicy().blocks(ask=ask, reply=reply)


def test_analysis_guard_rejects_invented_odds() -> None:
    reading = TarotReader(CARDS).analysis_input(
        LIVE_DEAL, language="uk", question=tarot_question(LIVE_ASK)
    )
    guard = TarotAnalysisGuard(FULL_DECK)
    assert guard.accepts(GOOD_ANALYSIS, reading)
    assert not guard.accepts(f"{GOOD_ANALYSIS} Шанс на спокій — 30%.", reading)


# --- The caption -----------------------------------------------------------------------


def test_an_odds_ask_ends_the_reading_with_one_no_odds_line() -> None:
    service = TarotSpreadService()
    question = tarot_question(LIVE_ASK)
    plain = service.view_for_dealt(LIVE_DEAL, language="uk", question=question)
    odds = service.view_for_dealt(LIVE_DEAL, language="uk", question=question, odds=True)
    assert ODDS_LINE_UK not in plain.message.text
    assert MOOD_LINE_UK in plain.message.text
    caption = odds.message.text
    assert caption.count(ODDS_LINE_UK) == 1
    assert MOOD_LINE_UK not in caption
    assert ODDS_LINE_UK in odds.history_text
    assert not _PERCENT.search(caption)
    assert HtmlSplitter().visible_length(caption) <= CAPTION_LIMIT
    bare = service.view_for_dealt(LIVE_DEAL, language="en", odds=True)
    assert bare.message.text.endswith(ODDS_LINE_EN)


# --- The recent spread window ------------------------------------------------------------


class _Spreads:
    def __init__(self, created_at: datetime) -> None:
        self._created_at = created_at

    async def list_open_in_chat(self, chat_id: int, thread_id: int = 0, kind: str | None = None):
        assert kind == TAROT_SPREAD_KIND
        return [
            PendingAction(
                id="s1",
                kind=TAROT_SPREAD_KIND,
                owner_user_id=None,
                chat_id=chat_id,
                thread_id=thread_id,
                payload={
                    "language": "uk",
                    "count": 3,
                    "cards": [{"key": hit.key, "reversed": hit.reversed} for hit in LIVE_DEAL],
                },
                prompt_message_id=1,
                expires_at=self._created_at + timedelta(days=7),
                consumed_at=None,
                created_at=self._created_at,
            )
        ]


@pytest.mark.asyncio
async def test_a_bare_verb_deals_only_inside_the_window() -> None:
    now = datetime.now(timezone.utc)
    fresh = TarotSpreadService(pending=_Spreads(now - timedelta(minutes=5)))
    stale = TarotSpreadService(pending=_Spreads(now - FOLLOW_UP_DEAL_WINDOW - timedelta(minutes=1)))
    assert await fresh.follow_up_ask(LIVE_FOLLOW_UP, chat_id=GROUP) is not None
    assert await stale.follow_up_ask(LIVE_FOLLOW_UP, chat_id=GROUP) is None
    assert await TarotSpreadService().follow_up_ask(LIVE_FOLLOW_UP, chat_id=GROUP) is None
    assert await fresh.follow_up_ask("дякую", chat_id=GROUP) is None


# --- Whole turns -----------------------------------------------------------------------


async def _live_spread(dp, bot):  # noqa: F811
    photos, _texts = await _feed(
        dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
    )
    assert len(photos) == 1
    return photos[0], _sent_photo_id(bot)


@pytest.mark.asyncio
@pytest.mark.parametrize("as_reply_to_spread", [False, True])
async def test_live_follow_up_deals_a_new_spread_instead_of_war_odds(
    sessions, bot, as_reply_to_spread: bool  # noqa: F811
) -> None:
    dp, _tarot, callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    reply.draft = ReplyDraft(text=LIVE_ODDS_REPLY, language="uk")
    try:
        caption, sent_id = await _live_spread(dp, bot)
        follow_up = (
            _reply_to_bot_photo(sent_id=sent_id, caption=caption, text=LIVE_FOLLOW_UP)
            if as_reply_to_spread
            else _message(
                text=f"Юко {LIVE_FOLLOW_UP}",
                chat_id=GROUP,
                chat_type="supergroup",
                language_code="uk",
                message_id=99,
            )
        )
        photos, texts = await _feed(dp, bot, follow_up)
    finally:
        messages.router._parent_router = None

    assert reply.calls == 0
    assert texts == []
    assert len(photos) == 1
    assert ODDS_LINE_UK in photos[0]
    assert not _PERCENT.search(photos[0])
    spreads = await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)
    assert len(spreads) == 2
    newest = spreads[-1]
    assert newest.payload["odds"] is True
    assert newest.payload["cards"] != spreads[0].payload["cards"]
    flipped = await callbacks.handle(
        f"cb:{newest.id}:p1", actor_id=8, chat_id=GROUP, message_id=_sent_photo_id(bot)
    )
    assert ODDS_LINE_UK in flipped.photo_caption


@pytest.mark.asyncio
async def test_a_bare_verb_with_no_spread_before_it_stays_a_chat_reply_without_war_odds(
    sessions, bot  # noqa: F811
) -> None:
    dp, _tarot, _callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    reply.draft = ReplyDraft(text=LIVE_ODDS_REPLY, language="uk")
    try:
        photos, texts = await _feed(
            dp,
            bot,
            _message(
                text=f"Юко {LIVE_FOLLOW_UP}", chat_id=GROUP, chat_type="supergroup", language_code="uk"
            ),
        )
    finally:
        messages.router._parent_router = None

    assert photos == []
    assert reply.calls == 1
    assert await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND) == []
    assert len(texts) == 1
    assert not _PERCENT.search(texts[0])
    assert uk.FORECAST_ODDS_REFUSAL in texts[0]
    assert uk.FORECAST_ODDS_DEAL_HINT in texts[0]


@pytest.mark.asyncio
async def test_an_odds_question_after_a_spread_keeps_the_cards_mood(sessions, bot) -> None:  # noqa: F811
    dp, _tarot, _callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    reply.draft = ReplyDraft(text="Карти кажуть: 70% що все налагодиться, 30% — ні.", language="uk")
    try:
        await _live_spread(dp, bot)
        photos, texts = await _feed(
            dp,
            bot,
            _message(
                text="Юко а які шанси, що далі буде краще?",
                chat_id=GROUP,
                chat_type="supergroup",
                language_code="uk",
                message_id=99,
            ),
        )
    finally:
        messages.router._parent_router = None

    assert photos == []
    assert reply.calls == 1
    assert "odds" in reply.last_system and "percentages" in reply.last_system
    assert len(texts) == 1
    assert not _PERCENT.search(texts[0])
    assert uk.FORECAST_ODDS_REFUSAL in texts[0]
    spread = (await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND))[0]
    for item in spread.payload["cards"]:
        assert CARDS[item["key"]].title_uk in texts[0]
    assert MOOD_LINE_UK in texts[0]


def test_refusal_copy_exists_in_both_languages() -> None:
    for strings in (uk, en):
        assert strings.FORECAST_ODDS_REFUSAL and strings.FORECAST_ODDS_DEAL_HINT
        assert parse_tarot_spread_ask(strings.FORECAST_ODDS_DEAL_HINT) is not None
