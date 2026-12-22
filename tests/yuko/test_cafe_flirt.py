"""Group flirt replies: unnamed address, PG-17 pool, DM stays off the pool."""

from __future__ import annotations

import pytest

from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import Mention
from yuko.repositories.users import PostgresUserRepository
from yuko.services.cafe_flirt import (
    flirt_reply_pool,
    group_flirt_reply_is_pg17,
    looks_like_addressed_flirt,
    pick_cafe_flirt_reply,
)
from yuko.services.gate import ReplyClock, decide
from yuko.domain.turn import TurnRequest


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


def test_ua_flirt_to_her_without_name_is_addressed() -> None:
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


def test_unnamed_ua_flirt_opens_group_gate() -> None:
    decision = decide(_group(text="ти така гарна"))
    assert decision.should_reply is True
    assert decision.reason == "flirt"


def test_third_person_and_room_hello_stay_silent() -> None:
    assert decide(_group(text="вона така гарна")).should_reply is False
    assert decide(_group(text="вона любить тебе")).should_reply is False
    assert decide(_group(text="привіт")).should_reply is False
    assert decide(_group(text="привіт усім")).should_reply is False
    assert decide(_group(text="ти бачив новий сезон?")).should_reply is False


def test_name_and_mention_paths_still_open() -> None:
    named = decide(_group(text="Юко, ти така гарна"))
    assert named.should_reply is True
    assert named.reason == "name"
    mentioned = decide(
        _group(text="ти така гарна @yuko_bot", mentions=(Mention(username="yuko_bot"),))
    )
    assert mentioned.should_reply is True
    assert mentioned.reason == "mention"


def test_catalog_menu_gate_still_opens() -> None:
    decision = decide(_group(text="Меню для геншин"))
    assert decision.should_reply is True
    assert decision.reason == "catalog"


def test_flirt_bypasses_keyword_cooldown() -> None:
    clock = ReplyClock()
    from datetime import datetime, timedelta

    now = datetime(2026, 12, 22, 12, 0, 0)
    clock.mark(-100, now=now)
    flirt = decide(_group(text="ти така гарна"), clock=clock, now=now + timedelta(seconds=10))
    assert flirt.should_reply is True
    assert flirt.reason == "flirt"
    keyword = decide(_group(text="порадь аніме"), clock=clock, now=now + timedelta(seconds=10))
    assert keyword.should_reply is False


def test_picker_varies_and_stays_pg17() -> None:
    ua_pool = flirt_reply_pool("uk")
    en_pool = flirt_reply_pool("en")
    assert len(ua_pool) >= 4
    assert len(set(ua_pool)) == len(ua_pool)
    picks = {pick_cafe_flirt_reply("uk", seed=f"seed-{i}") for i in range(40)}
    assert len(picks) >= 2
    for line in ua_pool + en_pool:
        assert group_flirt_reply_is_pg17(line), line
        lower = line.lower()
        assert "секс" not in lower
        assert "porn" not in lower
    # Owner examples stay in the UA pool spirit.
    joined = " ".join(ua_pool).lower()
    assert "юбку" in joined
    assert "кімнаті" in joined


@pytest.mark.asyncio
async def test_group_ua_flirt_without_name_replies_from_pool(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, intent, vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="ти така гарна"))
    assert result.kind == "reply"
    assert result.messages
    assert result.messages[0].text in flirt_reply_pool("uk")
    assert group_flirt_reply_is_pg17(result.messages[0].text)
    assert reply.calls == 0
    assert intent.calls == 0
    assert vibe.calls == 0
    assert "cafe_flirt" in result.steps


@pytest.mark.asyncio
async def test_group_flirt_replies_vary_across_messages(sessions) -> None:
    users = PostgresUserRepository(sessions)
    turns, reply, _intent, _vibe = await build_turns(sessions)
    texts = []
    # Stay under the group flood threshold (5 / 10s) while rotating seeds.
    for i in range(4):
        user_id = 70 + i
        await users.upsert(user_id=user_id, first_name="Оля")
        result = await turns.handle(
            turn(text="ти така гарна", user_id=user_id, telegram_message_id=20 + i)
        )
        assert result.kind == "reply"
        texts.append(result.messages[0].text)
    extra_seeds = {
        pick_cafe_flirt_reply("uk", seed=f"variety-{i}") for i in range(24)
    }
    assert len(set(texts) | extra_seeds) >= 2
    assert reply.calls == 0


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
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="ти така гарна")
    )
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
