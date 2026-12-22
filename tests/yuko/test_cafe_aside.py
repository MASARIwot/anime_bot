"""Unnamed group swear reactions and rare grammar hints."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import TurnRequest
from yuko.repositories.users import PostgresUserRepository
from yuko.services.cafe_aside import (
    aside_reply_is_pg17,
    classify_group_aside,
    looks_like_clear_swear,
    looks_like_obvious_grammar,
    obvious_grammar_fix,
    pick_grammar_aside,
    pick_swear_aside,
    swear_aside_pool,
)
from yuko.services.gate import GROUP_ASIDE_COOLDOWN, ReplyClock, decide


LIVE_SWEAR = "Бля, родина ненька завжди дбала про людей"
OBVIOUS_GRAMMAR = "сьогодні пять серій вийшло"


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


def test_live_blya_line_is_a_clear_swear() -> None:
    assert looks_like_clear_swear(LIVE_SWEAR) is True
    assert classify_group_aside(LIVE_SWEAR) == "swear"
    assert looks_like_clear_swear("бляшанка на полиці") is False


def test_obvious_missing_apostrophe_is_grammar() -> None:
    fix = obvious_grammar_fix(OBVIOUS_GRAMMAR)
    assert fix is not None
    assert fix.wrong == "пять"
    assert fix.right == "п'ять"
    assert looks_like_obvious_grammar("він дивится новий сезон") is True
    assert looks_like_obvious_grammar("сьогодні гарна погода") is False


def test_swear_reaction_opens_unnamed_group_gate() -> None:
    decision = decide(_group(text=LIVE_SWEAR))
    assert decision.should_reply is True
    assert decision.reason == "swear"


def test_grammar_correction_opens_unnamed_group_gate() -> None:
    decision = decide(_group(text=OBVIOUS_GRAMMAR))
    assert decision.should_reply is True
    assert decision.reason == "grammar"


def test_ordinary_unnamed_text_stays_silent() -> None:
    assert decide(_group(text="просто розмова")).should_reply is False
    assert decide(_group(text="родина ненька завжди дбала про людей")).should_reply is False
    assert decide(_group(text="сьогодні гарна погода")).should_reply is False


def test_named_request_still_opens() -> None:
    named = decide(_group(text="Юко, що взяти?"))
    assert named.should_reply is True
    assert named.reason == "name"
    named_swear = decide(_group(text="Юко, бля, що взяти?"))
    assert named_swear.should_reply is True
    assert named_swear.reason == "name"


def test_second_aside_inside_cooldown_is_ignored() -> None:
    clock = ReplyClock()
    now = datetime(2026, 12, 22, 15, 0, 0)
    first = decide(_group(text=LIVE_SWEAR), clock=clock, now=now)
    assert first.should_reply is True
    clock.mark_group_aside(-100, now=now)

    second_swear = decide(
        _group(text="блять, знову лаги", user_id=8),
        clock=clock,
        now=now + timedelta(seconds=20),
    )
    assert second_swear.should_reply is False

    grammar = decide(
        _group(text=OBVIOUS_GRAMMAR),
        clock=clock,
        now=now + timedelta(seconds=40),
    )
    assert grammar.should_reply is False


def test_aside_replies_again_after_the_cap() -> None:
    clock = ReplyClock()
    now = datetime(2026, 12, 22, 15, 0, 0)
    clock.mark_group_aside(-100, now=now)
    later = decide(
        _group(text=LIVE_SWEAR),
        clock=clock,
        now=now + GROUP_ASIDE_COOLDOWN + timedelta(seconds=1),
    )
    assert later.should_reply is True
    assert later.reason == "swear"


def test_aside_cooldown_does_not_block_named_or_catalog() -> None:
    clock = ReplyClock()
    now = datetime(2026, 12, 22, 15, 0, 0)
    clock.mark_group_aside(-100, now=now)
    soon = now + timedelta(seconds=30)

    named = decide(_group(text="Юко, що взяти?"), clock=clock, now=soon)
    assert named.should_reply is True
    assert named.reason == "name"

    catalog = decide(_group(text="Меню для геншин"), clock=clock, now=soon)
    assert catalog.should_reply is True
    assert catalog.reason == "catalog"

    flirt = decide(_group(text="ти така гарна"), clock=clock, now=soon)
    assert flirt.should_reply is True
    assert flirt.reason == "flirt"


def test_swear_pool_stays_pg17_and_does_not_echo() -> None:
    for line in swear_aside_pool("uk") + swear_aside_pool("en"):
        assert aside_reply_is_pg17(line), line
        lower = line.lower()
        assert "бля" not in lower
        assert "fuck" not in lower
    picked = pick_swear_aside("uk", seed="live")
    assert picked in swear_aside_pool("uk")
    hint = pick_grammar_aside("uk", obvious_grammar_fix(OBVIOUS_GRAMMAR))
    assert "п'ять" in hint
    assert aside_reply_is_pg17(hint)


@pytest.mark.asyncio
async def test_group_swear_without_name_replies_from_pool(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, intent, vibe = await build_turns(sessions)
    result = await turns.handle(turn(text=LIVE_SWEAR, telegram_message_id=80))
    assert result.kind == "reply"
    assert result.messages
    assert result.messages[0].text in swear_aside_pool("uk")
    assert aside_reply_is_pg17(result.messages[0].text)
    assert "бля" not in result.messages[0].text.lower()
    assert reply.calls == 0
    assert intent.calls == 0
    assert vibe.calls == 0
    assert "cafe_aside" in result.steps


@pytest.mark.asyncio
async def test_second_swear_in_same_chat_does_not_spam(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    turns, reply, _intent, _vibe = await build_turns(sessions)

    first = await turns.handle(turn(text=LIVE_SWEAR, telegram_message_id=81))
    assert first.kind == "reply"

    second = await turns.handle(
        turn(text="блять, знову лаги", user_id=8, telegram_message_id=82)
    )
    assert second.kind == "silence"
    assert second.messages == ()

    grammar = await turns.handle(turn(text=OBVIOUS_GRAMMAR, telegram_message_id=83))
    assert grammar.kind == "silence"
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_group_grammar_without_name_gets_short_hint(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text=OBVIOUS_GRAMMAR, telegram_message_id=84))
    assert result.kind == "reply"
    assert "п'ять" in result.messages[0].text
    assert reply.calls == 0
    assert "cafe_aside" in result.steps


@pytest.mark.asyncio
async def test_ordinary_unnamed_chat_stays_silent_in_turn(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(
        turn(text="родина ненька завжди дбала про людей", telegram_message_id=85)
    )
    assert result.kind == "silence"
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_named_request_still_uses_reply_model(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="Юко, що взяти?", telegram_message_id=86))
    assert result.kind == "reply"
    assert reply.calls == 1
    assert "cafe_aside" not in result.steps


@pytest.mark.asyncio
async def test_dm_swear_is_not_forced_onto_aside_pool(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text=LIVE_SWEAR, telegram_message_id=87)
    )
    assert result.kind == "reply"
    assert reply.calls == 1
    assert result.messages[0].text not in swear_aside_pool("uk")
    assert "cafe_aside" not in result.steps
