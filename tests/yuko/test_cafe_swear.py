"""Rare group reactions to clear мат, including a reply attached to a post."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import Mention, TurnRequest
from yuko.repositories.users import PostgresUserRepository
from yuko.services.cafe_swear import (
    looks_like_clear_swear,
    pick_swear_aside,
    swear_aside_pool,
    swear_reply_is_clean,
)
from yuko.services.gate import SWEAR_CHAT_COOLDOWN, ReplyClock, decide

LIVE_ROOM = "А я бля думаю, хулі мені скамели прям кожного дня хтось дзвонить"
NOW = datetime(2026, 12, 23, 9, 29, 0)


def _group(**overrides) -> TurnRequest:
    base = dict(
        chat_id=-100,
        user_id=7,
        chat_type="supergroup",
        thread_id=0,
        text="просто розмова",
        bot_id=99,
        bot_username="yuko_bot",
    )
    base.update(overrides)
    return TurnRequest(**base)


def test_live_cafe_lines_count_as_clear_swear() -> None:
    assert looks_like_clear_swear(LIVE_ROOM) is True
    assert looks_like_clear_swear("хулі знову лаги") is True
    assert looks_like_clear_swear("бляшанка на полиці") is False
    assert looks_like_clear_swear("Криворукі дибіли") is False
    assert looks_like_clear_swear("він написав «бля, знову»") is False
    assert looks_like_clear_swear("/report бля") is False


def test_swear_replies_stay_clean() -> None:
    for language in ("uk", "en"):
        for line in swear_aside_pool(language):
            assert swear_reply_is_clean(line), line
    picked = pick_swear_aside("uk", seed="live-room")
    assert picked in swear_aside_pool("uk")
    assert swear_reply_is_clean(picked)


def test_room_swear_opens_the_gate() -> None:
    decision = decide(_group(text=LIVE_ROOM), clock=ReplyClock(), now=NOW)
    assert decision.should_reply is True
    assert decision.reason == "swear"


def test_reply_to_a_post_with_swear_still_reacts() -> None:
    decision = decide(
        _group(text=LIVE_ROOM, reply_to_message_id=12, reply_to_user_id=3),
        clock=ReplyClock(),
        now=NOW,
    )
    assert decision.reason == "swear"


def test_swear_aimed_at_another_member_stays_silent() -> None:
    clock = ReplyClock()
    for request in (
        _group(text="Оль, бля, ти права"),
        _group(text="@sasha бля знову", mentions=(Mention(username="sasha"),)),
        _group(text=LIVE_ROOM, mentions=(Mention(user_id=3),)),
        _group(text=LIVE_ROOM, forward_label="Forwarded from Сашко"),
    ):
        decision = decide(request, clock=clock, now=NOW)
        assert decision.should_reply is False, request.text


def test_named_ask_with_swear_stays_on_the_reply_path() -> None:
    assert decide(_group(text="Юко, бля, що взяти?"), clock=ReplyClock(), now=NOW).reason == "name"


def test_directed_ask_with_swear_stays_a_keyword() -> None:
    assert decide(_group(text="погугли бля що там"), clock=ReplyClock(), now=NOW).reason == "keyword"


def test_swear_reaction_is_once_per_chat_window() -> None:
    clock = ReplyClock()
    clock.mark_swear_reaction(-100, now=NOW)
    soon = decide(_group(text=LIVE_ROOM, user_id=8), clock=clock, now=NOW + timedelta(minutes=1))
    assert soon.should_reply is False
    later = decide(
        _group(text=LIVE_ROOM, user_id=8),
        clock=clock,
        now=NOW + SWEAR_CHAT_COOLDOWN + timedelta(seconds=1),
    )
    assert later.reason == "swear"


@pytest.mark.asyncio
async def test_live_room_swear_gets_one_canned_reply(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Сашко")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(
        turn(
            text=LIVE_ROOM,
            telegram_message_id=91,
            reply_to_message_id=12,
            reply_to_user_id=3,
        )
    )
    assert result.kind == "reply"
    assert result.messages[0].text in swear_aside_pool("uk")
    assert "cafe_swear" in result.steps
    assert reply.calls == 0

    again = await turns.handle(turn(text="бля, ще раз", user_id=8, telegram_message_id=92))
    assert again.kind == "silence"
