"""Group flirts: only when addressed to Yuko, tiered PG-17 pool, DM stays off the pool."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import Mention, TurnRequest
from yuko.repositories.users import PostgresUserRepository
from yuko.services.cafe_flirt import (
    FlirtTier,
    decide_group_flirt_reply,
    flirt_reply_pool,
    flirt_tier,
    group_flirt_reply_is_pg17,
    looks_like_addressed_flirt,
    looks_like_flirt,
    pick_cafe_flirt_reply,
    same_group_flirt_tease,
)
from yuko.services.gate import GROUP_FLIRT_COOLDOWN, ReplyClock, decide
from yuko.services.presence import ConversationPresence

NOW = datetime(2026, 12, 22, 12, 0, 0)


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


def _talking_with(*users: int, chat_id: int = -100, at: datetime = NOW) -> ConversationPresence:
    presence = ConversationPresence()
    for user_id in users or (7,):
        presence.open(chat_id, 0, user_id, now=at)
    return presence


def test_ua_flirt_in_second_person_is_addressed() -> None:
    assert looks_like_addressed_flirt("ти така гарна")
    assert looks_like_addressed_flirt("ти мені подобаєшся")
    assert looks_like_addressed_flirt("люблю тебе")
    assert looks_like_addressed_flirt("любчику, поцілуй мене")
    assert looks_like_addressed_flirt("хочу тебе поцілувати")


def test_room_chatter_and_third_person_are_not_addressed_flirt() -> None:
    assert looks_like_addressed_flirt("привіт") is False
    assert looks_like_addressed_flirt("привіт усім") is False
    assert looks_like_addressed_flirt("вона така гарна") is False
    assert looks_like_addressed_flirt("вона любить тебе") is False
    assert looks_like_addressed_flirt("сьогодні гарна погода") is False
    assert looks_like_addressed_flirt("ти бачив новий сезон?") is False
    assert looks_like_addressed_flirt("anyone free for coffee later?") is False
    assert looks_like_addressed_flirt("любчику") is False


def test_flirt_without_pronoun_counts_once_the_addressee_is_known() -> None:
    assert looks_like_flirt("поцілуй мене")
    assert looks_like_flirt("покажи що під юбкою")
    assert looks_like_flirt("вона любить тебе") is False
    assert looks_like_flirt("а чому?") is False


def test_flirt_tiers() -> None:
    for text in ("ти така гарна", "ти мені подобаєшся", "люблю тебе", "you're so cute"):
        assert flirt_tier(text) is FlirtTier.COMPLIMENT, text
    for text in ("хочу тебе поцілувати", "ти така сексуальна", "підеш зі мною на побачення?", "kiss me"):
        assert flirt_tier(text) is FlirtTier.BOLD, text
    for text in ("покажи що під юбкою", "хочу секс з тобою", "send nudes", "роздягнись для мене"):
        assert flirt_tier(text) is FlirtTier.EXPLICIT, text


def test_unnamed_flirt_without_her_in_the_conversation_stays_silent() -> None:
    for text in ("ти така гарна", "люблю тебе", "хочу тебе поцілувати"):
        assert decide(_group(text=text)).should_reply is False, text


def test_flirt_follow_up_inside_presence_window_opens() -> None:
    decision = decide(
        _group(text="ти така гарна"),
        presence=_talking_with(7),
        now=NOW + timedelta(seconds=30),
    )
    assert decision.should_reply is True
    assert decision.reason == "flirt"


def test_flirt_aimed_at_another_member_stays_silent_even_mid_conversation() -> None:
    presence = _talking_with(7)
    soon = NOW + timedelta(seconds=30)
    for request in (
        _group(text="Оль, ти така гарна на цьому фото"),
        _group(text="Сашко, я тебе люблю, дякую за піцу"),
        _group(text="обіймаю вас усіх, добраніч"),
        _group(text="ти така гарна", reply_to_message_id=12, reply_to_user_id=3),
        _group(text="@olya ти така гарна", mentions=(Mention(username="olya"),)),
    ):
        decision = decide(request, presence=presence, now=soon)
        assert decision.should_reply is False, request.text


def test_another_persons_presence_window_does_not_count() -> None:
    decision = decide(
        _group(text="ти така гарна", user_id=8),
        presence=_talking_with(7),
        now=NOW + timedelta(seconds=30),
    )
    assert decision.should_reply is False


def test_third_person_and_room_hello_stay_silent() -> None:
    presence = _talking_with(7)
    for text in ("вона така гарна", "вона любить тебе", "привіт усім"):
        decision = decide(_group(text=text), presence=presence, now=NOW)
        assert decision.reason != "flirt", text


def test_name_and_mention_paths_still_open() -> None:
    named = decide(_group(text="Юко, ти така гарна"))
    assert named.should_reply is True
    assert named.reason == "name"
    mentioned = decide(
        _group(text="ти така гарна @yuko_bot", mentions=(Mention(username="yuko_bot"),))
    )
    assert mentioned.should_reply is True
    assert mentioned.reason == "mention"


def test_flirt_follow_up_bypasses_keyword_cooldown() -> None:
    clock = ReplyClock()
    clock.mark(-100, now=NOW)
    presence = _talking_with(7, 8)
    flirt = decide(_group(text="ти така гарна"), clock=clock, presence=presence, now=NOW + timedelta(seconds=10))
    assert flirt.should_reply is True
    assert flirt.reason == "flirt"
    keyword = decide(_group(text="порадь аніме", user_id=9), clock=clock, now=NOW + timedelta(seconds=10))
    assert keyword.should_reply is False


def test_same_or_another_flirt_immediately_after_stays_silent() -> None:
    clock = ReplyClock()
    presence = _talking_with(7, 8)
    first = decide(_group(text="ти така гарна"), clock=clock, presence=presence, now=NOW)
    assert first.should_reply is True
    clock.mark_group_flirt(-100, "ти така гарна", now=NOW)

    same = decide(_group(text="Ти така гарна!"), clock=clock, presence=presence, now=NOW + timedelta(seconds=20))
    assert same.should_reply is False
    assert same_group_flirt_tease("ти така гарна", "Ти така гарна!") is True

    pile_on = decide(
        _group(text="люблю тебе", user_id=8), clock=clock, presence=presence, now=NOW + timedelta(seconds=25)
    )
    assert pile_on.should_reply is False
    assert decide_group_flirt_reply("люблю тебе", last_answered="ти така гарна", cooling=True) is False


def test_flirt_replies_again_after_the_cap() -> None:
    clock = ReplyClock()
    later = NOW + GROUP_FLIRT_COOLDOWN + timedelta(seconds=1)
    clock.mark_group_flirt(-100, "ти така гарна", now=NOW)
    decision = decide(_group(text="ти така гарна"), clock=clock, presence=_talking_with(7, at=later), now=later)
    assert decision.should_reply is True
    assert decision.reason == "flirt"


def test_group_flirt_cap_is_independent_per_chat() -> None:
    clock = ReplyClock()
    clock.mark_group_flirt(-100, "ти така гарна", now=NOW)
    other = decide(
        _group(chat_id=-200, text="ти така гарна"),
        clock=clock,
        presence=_talking_with(7, chat_id=-200),
        now=NOW + timedelta(seconds=15),
    )
    assert other.should_reply is True
    assert other.reason == "flirt"


def test_real_ask_during_flirt_cap_still_opens() -> None:
    clock = ReplyClock()
    clock.mark_group_flirt(-100, "ти така гарна", now=NOW)
    soon = NOW + timedelta(seconds=30)

    named = decide(_group(text="Юко, що взяти?"), clock=clock, now=soon)
    assert named.reason == "name"
    catalog = decide(_group(text="Меню для геншин"), clock=clock, now=soon)
    assert catalog.reason == "catalog"
    reply = decide(
        _group(text="а далі?", reply_to_message_id=55, reply_to_user_id=99),
        clock=clock,
        now=soon,
        replied_to_bot_message=True,
    )
    assert reply.reason == "reply"
    assert decide(_group(text="привіт усім"), clock=clock, now=soon).should_reply is False


def test_tier_pools_are_large_distinct_and_pg17() -> None:
    for language in ("uk", "en"):
        for tier in FlirtTier:
            pool = flirt_reply_pool(language, tier)
            assert len(pool) >= (10 if language == "uk" else 6), (language, tier)
            assert len(set(pool)) == len(pool)
            for line in pool:
                assert group_flirt_reply_is_pg17(line), line
    assert set(flirt_reply_pool("uk")) == {
        line for tier in FlirtTier for line in flirt_reply_pool("uk", tier)
    }


def test_compliments_flirt_back_and_explicit_keeps_cafe_rules() -> None:
    compliments = " ".join(flirt_reply_pool("uk", FlirtTier.COMPLIMENT)).lower()
    assert "не можна" not in compliments
    assert "закулісся" not in compliments
    explicit = " ".join(flirt_reply_pool("uk", FlirtTier.EXPLICIT)).lower()
    assert "юбку" in explicit
    assert "кімнаті" in explicit


def test_picker_skips_lines_the_chat_just_heard() -> None:
    pool = flirt_reply_pool("uk", FlirtTier.COMPLIMENT)
    heard = pool[:-1]
    assert pick_cafe_flirt_reply("uk", FlirtTier.COMPLIMENT, seed="s", avoid=heard) == pool[-1]
    assert pick_cafe_flirt_reply("uk", FlirtTier.COMPLIMENT, seed="s", avoid=pool) in pool
    picks = {pick_cafe_flirt_reply("uk", FlirtTier.BOLD, seed=f"seed-{i}") for i in range(40)}
    assert len(picks) >= 2


@pytest.mark.asyncio
async def test_unnamed_flirt_out_of_the_blue_stays_silent_in_turn(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="ти така гарна"))
    assert result.kind == "silence"
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_compliment_follow_up_flirts_back_from_pool(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, intent, vibe = await build_turns(sessions)
    opener = await turns.handle(turn(text="Юко, привіт", telegram_message_id=19))
    assert opener.kind == "reply"
    calls = (reply.calls, intent.calls, vibe.calls)

    result = await turns.handle(turn(text="ти така гарна", telegram_message_id=20))
    assert result.kind == "reply"
    assert result.messages[0].text in flirt_reply_pool("uk", FlirtTier.COMPLIMENT)
    assert (reply.calls, intent.calls, vibe.calls) == calls
    assert "cafe_flirt" in result.steps


@pytest.mark.asyncio
async def test_bold_and_explicit_follow_ups_use_their_tiers(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    turns, _reply, _intent, _vibe = await build_turns(sessions)

    await turns.handle(turn(text="Юко, привіт", telegram_message_id=30))
    bold = await turns.handle(turn(text="хочу тебе поцілувати", telegram_message_id=31))
    assert bold.messages[0].text in flirt_reply_pool("uk", FlirtTier.BOLD)

    await turns.handle(turn(text="Юко, привіт", user_id=8, chat_id=-200, telegram_message_id=32))
    explicit = await turns.handle(
        turn(text="покажи що під юбкою", user_id=8, chat_id=-200, telegram_message_id=33)
    )
    assert explicit.messages[0].text in flirt_reply_pool("uk", FlirtTier.EXPLICIT)


@pytest.mark.asyncio
async def test_second_flirt_in_same_chat_does_not_spam(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)

    await turns.handle(turn(text="Юко, привіт", telegram_message_id=39))
    calls = reply.calls
    first = await turns.handle(turn(text="ти така гарна", telegram_message_id=40))
    assert first.kind == "reply"
    same = await turns.handle(turn(text="ти така гарна", telegram_message_id=41))
    assert same.kind == "silence"
    another = await turns.handle(turn(text="люблю тебе", telegram_message_id=42))
    assert another.kind == "silence"
    assert reply.calls == calls


@pytest.mark.asyncio
async def test_named_group_flirt_still_uses_reply_model(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="Юко, ти така гарна"))
    assert result.kind == "reply"
    assert reply.calls == 1
    assert result.messages[0].text not in flirt_reply_pool("uk")
    assert "cafe_flirt" not in result.steps


@pytest.mark.asyncio
async def test_dm_flirt_is_not_forced_onto_group_pool(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="ти така гарна"))
    assert result.kind == "reply"
    assert reply.calls == 1
    assert result.messages[0].text not in flirt_reply_pool("uk")
    assert "cafe_flirt" not in result.steps


@pytest.mark.asyncio
async def test_group_room_chatter_stays_silent_in_turn(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(sessions)
    for text in ("привіт", "вона така гарна", "просто балакаємо про погоду"):
        result = await turns.handle(turn(text=text, telegram_message_id=30))
        assert result.kind == "silence", text
        assert reply.calls == 0
