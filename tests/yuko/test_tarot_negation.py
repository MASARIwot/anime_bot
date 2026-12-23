"""«Юко, не розкидай таро» does not deal (#173).

Found while fixing #171: ``parse_tarot_spread_ask("не розкидай таро")`` returned a
three-card ask. The follow-up parser skipped a negated verb; the full-ask parser
did not, so a group asking Yuko not to deal got a spread photo.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tests.yuko.test_taro_command import _feed, _message, bot  # noqa: F401
from tests.yuko.test_tarot_analysis import GROUP, LIVE_ASK, _wire_spread_bot
from tests.yuko.test_tarot_odds import LIVE_FOLLOW_UP, LIVE_RETRY
from yuko.domain.tarot import (
    ONE_CARD_COUNT,
    TAROT_SPREAD_KIND,
    parse_tarot_follow_up_deal,
    parse_tarot_spread_ask,
)
from yuko.domain.turn import ReplyDraft
from yuko.telegram.handlers import messages

NEGATED_ASK = "Юко, не розкидай таро"
NEGATED_DAILY_ASK = "Юко, не тягни карту дня"
_START = datetime(2026, 12, 23, 11, 0, tzinfo=timezone.utc)


class _FrozenClock:
    def __init__(self, now: datetime = _START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


# --- Parsing -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "не розкидай таро",
        NEGATED_ASK,
        "Юко, НЕ розкидай мені таро",
        "не розкладай таро на тиждень",
        "не треба розкидати таро",
        "не хочу таро",
        "таро не розкидай",
        "не розкидай карти",
        "не витягуй мені одну карту",
        "don't draw tarot",
        "do not do tarot",
    ],
)
def test_a_negated_ask_does_not_deal(text: str) -> None:
    assert parse_tarot_spread_ask(text) is None
    assert parse_tarot_follow_up_deal(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "розкинь таро",
        "Юко, розкидай таро",
        "розкинь карти",
        "не знаю, розкинь таро",
        "не розкидай таро, а розкинь карти",
        LIVE_ASK,
        LIVE_RETRY,
    ],
)
def test_a_plain_ask_still_deals(text: str) -> None:
    assert parse_tarot_spread_ask(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "не тягни карту дня",
        "не треба карту дня",
        NEGATED_DAILY_ASK,
        "не треба мені карту дня",
        "не треба тягнути карту дня",
        "не витягуй мені карту дня",
        "не хочу карту дня",
        "карту дня не тягни",
        "карту дня не треба тягнути",
        "don't draw the card of the day",
        "do not pull a daily card",
    ],
)
def test_a_negated_daily_card_ask_does_not_deal(text: str) -> None:
    assert parse_tarot_spread_ask(text) is None
    assert parse_tarot_follow_up_deal(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "карта дня",
        "Юко, карта дня",
        "тягни карту дня",
        "витягни мені карту дня",
        "хочу карту дня",
        "card of the day",
        "draw me the card of the day",
        "не знаю, тягни карту дня",
        "не розкидай таро, а тягни карту дня",
    ],
)
def test_a_plain_daily_card_ask_still_deals_one_card(text: str) -> None:
    ask = parse_tarot_spread_ask(text)
    assert ask is not None and ask.daily and ask.count == ONE_CARD_COUNT


def test_the_odds_and_redeal_flags_still_ride_on_a_plain_ask() -> None:
    retry = parse_tarot_spread_ask(LIVE_RETRY)
    assert retry is not None and retry.odds and retry.redeal
    follow_up = parse_tarot_follow_up_deal(LIVE_FOLLOW_UP)
    assert follow_up is not None and follow_up.odds and follow_up.redeal


# --- Whole turns -----------------------------------------------------------------------


def _group_message(text: str, *, message_id: int):
    return _message(
        text=text, chat_id=GROUP, chat_type="supergroup", language_code="uk", message_id=message_id
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("after_a_spread", [False, True])
async def test_a_negated_ask_gets_a_reply_not_a_spread(
    sessions, bot, after_a_spread: bool  # noqa: F811
) -> None:
    dp, _tarot, _callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(
        sessions, clock=_FrozenClock()
    )
    reply.draft = ReplyDraft(text="Добре, не буду.", language="uk")
    try:
        if after_a_spread:
            photos, _texts = await _feed(dp, bot, _group_message(LIVE_ASK, message_id=41))
            assert len(photos) == 1
        photos, texts = await _feed(dp, bot, _group_message(NEGATED_ASK, message_id=42))
    finally:
        messages.router._parent_router = None

    assert photos == []
    assert texts == ["Добре, не буду."]
    assert reply.calls == 1
    spreads = await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)
    assert len(spreads) == (1 if after_a_spread else 0)


@pytest.mark.asyncio
async def test_a_negated_daily_card_ask_gets_a_reply_not_a_card(sessions, bot) -> None:  # noqa: F811
    dp, _tarot, _callbacks, _pending, _messages_repo, reply, _intent = await _wire_spread_bot(
        sessions, clock=_FrozenClock()
    )
    reply.draft = ReplyDraft(text="Добре, не буду.", language="uk")
    try:
        photos, texts = await _feed(dp, bot, _group_message(NEGATED_DAILY_ASK, message_id=43))
    finally:
        messages.router._parent_router = None

    assert photos == []
    assert texts == ["Добре, не буду."]
    assert reply.calls == 1
