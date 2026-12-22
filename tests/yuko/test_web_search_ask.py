"""Direct search asks must run web search and ground the reply."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.gate import decide
from yuko.services.web_ask import (
    contentful_search_query,
    looks_like_current_info_ask,
    looks_like_search_ask,
    topic_from_recent_user_lines,
)


def test_search_ask_helpers_ukrainian_follow_up() -> None:
    assert looks_like_search_ask("Погугли")
    assert looks_like_search_ask("Юко, погугли пружини під пірамідами")
    assert looks_like_search_ask("google pyramid springs")
    assert not looks_like_search_ask("research methods in archaeology")
    assert contentful_search_query("Погугли") == ""
    assert contentful_search_query("Юко, погугли пружини під пірамідами") == "пружини під пірамідами"
    assert looks_like_current_info_ask("останні відкриття про піраміди")
    assert looks_like_current_info_ask("хто виграв Steam Awards 2026?")
    assert looks_like_current_info_ask("чи Elden Ring взяв голосування Steam?")
    topic = topic_from_recent_user_lines(
        [
            "Погугли",
            "Може їй накинути щоб про конспірологію знала",
            "пружини під пірамідами і останні відкриття?",
        ],
        current_text="Погугли",
    )
    assert "пірамід" in topic
    assert "погугли" not in topic


def test_bare_pogugly_opens_group_gate() -> None:
    decision = decide(turn(text="Погугли"))
    assert decision.should_reply is True
    assert decision.reason == "keyword"


@pytest.mark.asyncio
async def test_named_search_ask_runs_web_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Зараз гляну.", language="uk")),
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, погугли пружини під пірамідами")
    )
    assert result.kind == "reply"
    assert web.context_calls == ["пружини під пірамідами"]
    assert "Live web results" in reply.last_user_text
    assert "unverified claims" in reply.last_user_text
    assert "only say you searched" in reply.last_system


@pytest.mark.asyncio
async def test_classifier_web_search_without_query_still_searches(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query=None),
        reply=FakeReply(ReplyDraft(text="Дивлюсь джерела.", language="uk")),
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, погугли Mezha DDR5 news")
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "mezha ddr5" in web.context_calls[0]
    assert "Live web results" in reply.last_user_text


@pytest.mark.asyncio
async def test_follow_up_pogugly_searches_recent_pyramid_topic(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Habib")
    await users.upsert(user_id=8, first_name="Oleksandr")
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=7,
        role="user",
        content="пружини під пірамідами і останні відкриття?",
        telegram_message_id=1,
    )
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=8,
        role="user",
        content="Може їй накинути щоб про конспірологію знала",
        telegram_message_id=2,
    )
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query=None),
        reply=FakeReply(
            ReplyDraft(
                text="Пошукала: чітких новин, що підтверджують пружини, немає.",
                language="uk",
            )
        ),
        web=web,
    )
    result = await turns.handle(
        turn(
            user_id=8,
            display_name="Oleksandr",
            text="Юко, Погугли",
            telegram_message_id=3,
        )
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "пірамід" in web.context_calls[0]
    assert "Live web results" in reply.last_user_text
    assert "conspiracy" in reply.last_user_text


@pytest.mark.asyncio
async def test_current_info_ask_runs_web_search_when_classifier_misses(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Habib")
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Глянула відкриті джерела.", language="uk")),
        web=web,
    )
    result = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="Юко, які останні відкриття про пружини під пірамідами?",
        )
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "пірамід" in web.context_calls[0]
    assert "Live web results" in reply.last_user_text


@pytest.mark.asyncio
async def test_empty_search_results_stay_in_the_reply_prompt(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb(miss=True)
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Чітких підтверджень не знайшла.", language="uk")),
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, погугли хвильова зброя пірамід")
    )
    assert result.kind == "reply"
    assert web.context_calls
    assert "found no clear results" in reply.last_user_text
    assert "unconfirmed" in reply.last_user_text


@pytest.mark.asyncio
async def test_bare_search_ask_without_topic_does_not_claim_a_search(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query=None),
        reply=FakeReply(ReplyDraft(text="Що саме погуглити?", language="uk")),
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, погугли"))
    assert result.kind == "reply"
    assert web.context_calls == []
    assert "Do not claim you searched" in reply.last_user_text
    assert "Live web results" not in reply.last_user_text
