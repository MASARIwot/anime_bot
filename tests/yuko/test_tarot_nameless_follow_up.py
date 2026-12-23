"""A nameless follow-up deal after a spread is heard without a reply (#182).

Live on 2960e7b: «Юко розкинь таро що очікувати наступного тижня в Україні»
dealt a spread. About 29 seconds later the standalone line «а тепер розкидай
по вірогідностям що буде далі» got silence. The same line as a reply to the
photo dealt. Earlier turn tests sent the follow-up either as a reply or with
«Юко», so they never hit the unnamed group gate.
"""

from __future__ import annotations

import re

import pytest

from tests.yuko.test_taro_command import _feed, _message, bot  # noqa: F401
from tests.yuko.test_tarot_analysis import (
    GROUP,
    LIVE_ASK,
    _sent_photo_id,
    _wire_spread_bot,
)
from tests.yuko.test_tarot_follow_up import _reply_to_bot_photo
from yuko.domain.tarot import TAROT_SPREAD_KIND, parse_tarot_follow_up_deal
from yuko.domain.turn import ReplyDraft
from yuko.services.presence import ConversationPresence
from yuko.services.tarot_reader import ODDS_LINE_UK
from yuko.telegram.handlers import messages

# The live miss: no «Юко», not a reply to the spread photo.
LIVE_NAMELESS_FOLLOW_UP = "а тепер розкидай по вірогідностям що буде далі"
_PERCENT = re.compile(r"\d+\s*%")


def _group_message(text: str, *, message_id: int):
    return _message(
        text=text, chat_id=GROUP, chat_type="supergroup", language_code="uk", message_id=message_id
    )


def test_the_live_nameless_line_is_a_follow_up_deal() -> None:
    assert parse_tarot_follow_up_deal(LIVE_NAMELESS_FOLLOW_UP) is not None


async def _deal_live_spread(dp, bot):  # noqa: F811
    photos, _texts = await _feed(dp, bot, _group_message(LIVE_ASK, message_id=41))
    assert len(photos) == 1
    return photos[0]


def _assert_odds_spread(photos: list[str], texts: list[str], reply) -> None:
    assert texts == []
    assert reply.calls == 0
    assert len(photos) == 1
    assert ODDS_LINE_UK in photos[0]
    assert not _PERCENT.search(photos[0])


@pytest.mark.asyncio
@pytest.mark.parametrize("as_reply_to_spread", [False, True])
async def test_nameless_follow_up_after_a_spread_deals_like_a_reply(
    sessions, bot, as_reply_to_spread: bool  # noqa: F811
) -> None:
    dp, _tarot, _callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    reply.draft = ReplyDraft(text="MODEL_SHOULD_NOT_RUN", language="uk")
    try:
        caption = await _deal_live_spread(dp, bot)
        follow_up = (
            _reply_to_bot_photo(
                sent_id=_sent_photo_id(bot), caption=caption, text=LIVE_NAMELESS_FOLLOW_UP
            )
            if as_reply_to_spread
            else _group_message(LIVE_NAMELESS_FOLLOW_UP, message_id=42)
        )
        photos, texts = await _feed(dp, bot, follow_up)
    finally:
        messages.router._parent_router = None

    _assert_odds_spread(photos, texts, reply)
    spreads = await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)
    assert len(spreads) == 2
    assert spreads[-1].payload["odds"] is True
    assert spreads[-1].payload["question"] == {"text": "що буде далі в Україні", "yes_no": False}


@pytest.mark.asyncio
async def test_nameless_follow_up_still_deals_after_the_presence_window_is_gone(
    sessions, bot  # noqa: F811
) -> None:
    """The 30-minute deal window is chat-scoped; the 2-minute presence window is not."""
    dp, _tarot, _callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    reply.draft = ReplyDraft(text="MODEL_SHOULD_NOT_RUN", language="uk")
    try:
        await _deal_live_spread(dp, bot)
        dp["turns"]._presence = ConversationPresence()
        photos, texts = await _feed(dp, bot, _group_message(LIVE_NAMELESS_FOLLOW_UP, message_id=42))
    finally:
        messages.router._parent_router = None

    _assert_odds_spread(photos, texts, reply)
    assert len(await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)) == 2


@pytest.mark.asyncio
async def test_a_nameless_follow_up_deal_with_no_spread_stays_silent(sessions, bot) -> None:  # noqa: F811
    dp, _tarot, _callbacks, pending, _messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    reply.draft = ReplyDraft(text="MODEL_SHOULD_NOT_RUN", language="uk")
    try:
        photos, texts = await _feed(dp, bot, _group_message(LIVE_NAMELESS_FOLLOW_UP, message_id=42))
    finally:
        messages.router._parent_router = None

    assert photos == []
    assert texts == []
    assert reply.calls == 0
    assert await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND) == []
