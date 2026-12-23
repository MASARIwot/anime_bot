"""No unsolicited swear remarks; rare, Ukrainian-only grammar hints."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import Mention, TurnRequest
from yuko.repositories.users import PostgresUserRepository
from yuko.services.cafe_aside import (
    aside_reply_is_pg17,
    looks_like_obvious_grammar,
    looks_ukrainian,
    obvious_grammar_fix,
    pick_grammar_aside,
)
from yuko.services.gate import GRAMMAR_CHAT_COOLDOWN, GRAMMAR_USER_COOLDOWN, ReplyClock, decide

LIVE_SWEAR = "Бля, родина ненька завжди дбала про людей"
OBVIOUS_GRAMMAR = "сьогодні пять серій вийшло"
NOW = datetime(2026, 12, 22, 15, 0, 0)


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


def test_unnamed_swear_gets_a_rare_reaction() -> None:
    for text in (LIVE_SWEAR, "блять, знову лаги", "бля, який крутий тайтл", "damn this episode"):
        decision = decide(_group(text=text), clock=ReplyClock(), now=NOW)
        assert decision.should_reply is True, text
        assert decision.reason == "swear", text


def test_obvious_missing_apostrophe_is_grammar() -> None:
    fix = obvious_grammar_fix(OBVIOUS_GRAMMAR)
    assert fix is not None
    assert fix.wrong == "пять"
    assert fix.right == "п'ять"
    assert looks_like_obvious_grammar("він дивится новий сезон і плаче") is True
    assert looks_like_obvious_grammar("сьогодні гарна погода") is False


def test_russian_lines_never_get_a_hint() -> None:
    for text in (
        "кажется, он прав",
        "это не считается",
        "пять минут и иду",
        "моё имя Оля",
        "из памяти не выходит",
        "пять серій, и всё",
    ):
        assert looks_like_obvious_grammar(text) is False, text
    assert looks_ukrainian("сьогодні пять серій") is True
    assert looks_ukrainian("пять минут") is False


def test_quotes_never_get_a_hint() -> None:
    assert looks_like_obvious_grammar("він написав «сьогодні пять серій»") is False
    assert looks_like_obvious_grammar('"сьогодні пять серій" — так і сказав') is False
    assert looks_like_obvious_grammar("> сьогодні пять серій") is False


def test_hint_is_ukrainian_and_pg17() -> None:
    hint = pick_grammar_aside(obvious_grammar_fix(OBVIOUS_GRAMMAR))
    assert hint == "Тихенька правка: краще «п'ять»~"
    assert aside_reply_is_pg17(hint)


def test_grammar_hint_opens_for_a_room_line() -> None:
    decision = decide(_group(text=OBVIOUS_GRAMMAR), clock=ReplyClock(), now=NOW)
    assert decision.should_reply is True
    assert decision.reason == "grammar"


def test_grammar_hint_stays_out_of_lines_for_someone_else() -> None:
    clock = ReplyClock()
    for request in (
        _group(text="Оль, сьогодні пять серій вийшло"),
        _group(text="@sasha сьогодні пять серій вийшло", mentions=(Mention(username="sasha"),)),
        _group(text=OBVIOUS_GRAMMAR, mentions=(Mention(user_id=3),)),
        _group(text=OBVIOUS_GRAMMAR, reply_to_message_id=12, reply_to_user_id=3),
        _group(text=OBVIOUS_GRAMMAR, forward_label="Forwarded from Сашко"),
    ):
        assert decide(request, clock=clock, now=NOW).should_reply is False, request


def test_grammar_hint_is_rare_per_chat_and_per_person() -> None:
    clock = ReplyClock()
    clock.mark_grammar_hint(-100, 7, now=NOW)

    other_person_soon = decide(_group(text=OBVIOUS_GRAMMAR, user_id=8), clock=clock, now=NOW + timedelta(hours=1))
    assert other_person_soon.should_reply is False

    after_chat_cap = NOW + GRAMMAR_CHAT_COOLDOWN + timedelta(minutes=1)
    other_person_later = decide(_group(text=OBVIOUS_GRAMMAR, user_id=8), clock=clock, now=after_chat_cap)
    assert other_person_later.reason == "grammar"
    same_person_later = decide(_group(text=OBVIOUS_GRAMMAR), clock=clock, now=after_chat_cap)
    assert same_person_later.should_reply is False

    next_day = NOW + GRAMMAR_USER_COOLDOWN + timedelta(minutes=1)
    assert decide(_group(text=OBVIOUS_GRAMMAR), clock=clock, now=next_day).reason == "grammar"


def test_named_request_still_opens() -> None:
    assert decide(_group(text="Юко, що взяти?")).reason == "name"
    assert decide(_group(text="Юко, бля, що взяти?")).reason == "name"


@pytest.mark.asyncio
async def test_group_swear_without_name_gets_a_canned_reaction(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text=LIVE_SWEAR, telegram_message_id=80))
    assert result.kind == "reply"
    assert result.messages
    assert "бля" not in result.messages[0].text.lower()
    assert "cafe_swear" in result.steps
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_group_grammar_hint_lands_once(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    turns, reply, _intent, _vibe = await build_turns(sessions)

    first = await turns.handle(turn(text=OBVIOUS_GRAMMAR, telegram_message_id=84, language_code="en"))
    assert first.kind == "reply"
    assert first.messages[0].text == "Тихенька правка: краще «п'ять»~"
    assert "cafe_aside" in first.steps

    second = await turns.handle(turn(text="він дивится новий сезон і плаче", user_id=8, telegram_message_id=85))
    assert second.kind == "silence"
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
async def test_dm_swear_goes_to_the_reply_model(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(chat_type="private", chat_id=7, text=LIVE_SWEAR, telegram_message_id=87))
    assert result.kind == "reply"
    assert reply.calls == 1
    assert "cafe_aside" not in result.steps
