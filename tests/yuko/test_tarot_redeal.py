"""«Розкидай» right after a spread deals again, even inside the group repeat window (#171).

Live on e6b248c: «Юко розкинь таро що очікувати наступного тижня в Україні»
dealt a spread; about 30 seconds later «а тепер розкидай по вірогідностям що
буде далі» got «Я щойно розклала тобі карти — гортай той розклад вище.» The
follow-up parser accepted the line, but the two-minute group repeat window
answered first. The #166 turn tests ran on a clock that jumps past that window.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

from tests.yuko.helpers import turn
from tests.yuko.test_taro_command import _feed, _message, bot  # noqa: F401
from tests.yuko.test_tarot_analysis import (
    GROUP,
    LIVE_ASK,
    _sent_photo_id,
    _wire_spread_bot,
)
from tests.yuko.test_tarot_follow_up import _reply_to_bot_photo
from tests.yuko.test_tarot_odds import LIVE_FOLLOW_UP, LIVE_ODDS_REPLY, LIVE_RETRY
from yuko.domain.tarot import (
    GROUP_REPEAT_WINDOW,
    TAROT_SPREAD_KIND,
    parse_tarot_follow_up_deal,
    parse_tarot_spread_ask,
)
from yuko.domain.turn import ReplyDraft
from yuko.i18n import uk
from yuko.services.tarot import RecentGroupDeals, TarotSpreadService
from yuko.services.tarot_reader import ODDS_LINE_UK
from yuko.telegram.handlers import messages

_PERCENT = re.compile(r"\d+\s*%")
_START = datetime(2026, 12, 23, 11, 0, tzinfo=timezone.utc)


class _FrozenClock:
    def __init__(self, now: datetime = _START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


# --- Parsing -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ask",
    [
        parse_tarot_follow_up_deal(LIVE_FOLLOW_UP),
        parse_tarot_follow_up_deal("а тепер розкинь ще"),
        parse_tarot_follow_up_deal("deal again"),
        parse_tarot_spread_ask(LIVE_RETRY),
        parse_tarot_spread_ask("а тепер розкидай таро на любов"),
    ],
)
def test_a_redeal_verb_marks_the_ask(ask) -> None:
    assert ask is not None and ask.redeal


@pytest.mark.parametrize("text", ["кинь таро", "зроби мені таро", "карта дня", "/taro", "tarot spread"])
def test_an_ask_without_a_redeal_verb_is_not_a_redeal(text: str) -> None:
    ask = parse_tarot_spread_ask(text)
    assert ask is not None and not ask.redeal


def test_the_repeat_key_ignores_case_punctuation_and_spacing() -> None:
    first = parse_tarot_follow_up_deal("Юко, а тепер  розкидай!")
    second = parse_tarot_follow_up_deal("а тепер розкидай")
    assert first is not None and second is not None
    assert first.repeat_key == second.repeat_key == "а тепер розкидай"


# --- The repeat window ---------------------------------------------------------------


def test_recent_group_deals_lets_a_new_redeal_through_and_holds_a_plain_repeat() -> None:
    recent = RecentGroupDeals()
    spread = parse_tarot_spread_ask(LIVE_ASK)
    follow_up = parse_tarot_follow_up_deal(LIVE_FOLLOW_UP)
    plain = parse_tarot_spread_ask("кинь таро")
    recent.note(GROUP, 7, spread, now=_START)
    soon = _START + timedelta(seconds=30)
    assert not recent.is_repeat(GROUP, 7, follow_up, now=soon)
    assert recent.is_repeat(GROUP, 7, spread, now=soon)
    assert recent.is_repeat(GROUP, 7, plain, now=soon)
    assert not recent.is_repeat(GROUP, 8, plain, now=soon)
    recent.note(GROUP, 7, follow_up, now=soon)
    assert recent.is_repeat(GROUP, 7, follow_up, now=soon + timedelta(seconds=5))
    assert not recent.is_repeat(GROUP, 7, plain, now=soon + GROUP_REPEAT_WINDOW + timedelta(seconds=1))


@pytest.mark.asyncio
async def test_open_view_deals_a_redeal_inside_the_window_and_repeats_the_same_ask() -> None:
    clock = _FrozenClock()
    service = TarotSpreadService(clock=clock)
    first = await service.open_view(turn(text=LIVE_ASK, chat_id=GROUP, telegram_message_id=1), language="uk")
    assert first is not None and not first.repeat

    clock.now += timedelta(seconds=30)
    follow_up = await service.open_view(
        turn(text=LIVE_FOLLOW_UP, chat_id=GROUP, telegram_message_id=2),
        language="uk",
        ask=parse_tarot_follow_up_deal(LIVE_FOLLOW_UP),
    )
    assert follow_up is not None and not follow_up.repeat
    assert follow_up.message.photo_path
    assert ODDS_LINE_UK in follow_up.message.text
    assert not _PERCENT.search(follow_up.message.text)

    clock.now += timedelta(seconds=10)
    retry = await service.open_view(turn(text=LIVE_RETRY, chat_id=GROUP, telegram_message_id=3), language="uk")
    assert retry is not None and not retry.repeat and retry.message.photo_path

    clock.now += timedelta(seconds=10)
    same = await service.open_view(turn(text=LIVE_RETRY, chat_id=GROUP, telegram_message_id=4), language="uk")
    assert same is not None and same.repeat
    assert same.message.text == uk.TAROT_GROUP_REPEAT


# --- Whole turns -----------------------------------------------------------------------


def _group_message(text: str, *, message_id: int):
    return _message(
        text=text, chat_id=GROUP, chat_type="supergroup", language_code="uk", message_id=message_id
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("as_reply_to_spread", [False, True])
async def test_an_immediate_follow_up_deals_a_new_spread_through_the_turn(
    sessions, bot, as_reply_to_spread: bool  # noqa: F811
) -> None:
    dp, _tarot, _callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(
        sessions, clock=_FrozenClock()
    )
    reply.draft = ReplyDraft(text=LIVE_ODDS_REPLY, language="uk")
    try:
        photos, _texts = await _feed(dp, bot, _group_message(LIVE_ASK, message_id=41))
        assert len(photos) == 1
        follow_up = (
            _reply_to_bot_photo(sent_id=_sent_photo_id(bot), caption=photos[0], text=LIVE_FOLLOW_UP)
            if as_reply_to_spread
            else _group_message(f"Юко {LIVE_FOLLOW_UP}", message_id=42)
        )
        photos, texts = await _feed(dp, bot, follow_up)
    finally:
        messages.router._parent_router = None

    assert texts == []
    assert reply.calls == 0
    assert len(photos) == 1
    assert ODDS_LINE_UK in photos[0]
    assert not _PERCENT.search(photos[0])
    spreads = await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)
    assert len(spreads) == 2
    assert spreads[-1].payload["odds"] is True


@pytest.mark.asyncio
async def test_a_plain_repeat_of_the_same_ask_still_gets_the_repeat_line(sessions, bot) -> None:  # noqa: F811
    dp, _tarot, _callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(
        sessions, clock=_FrozenClock()
    )
    try:
        await _feed(dp, bot, _group_message(LIVE_ASK, message_id=41))
        photos, texts = await _feed(dp, bot, _group_message(LIVE_ASK, message_id=42))
    finally:
        messages.router._parent_router = None

    assert photos == []
    assert texts == [uk.TAROT_GROUP_REPEAT]
    assert reply.calls == 0
    assert len(await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)) == 1
