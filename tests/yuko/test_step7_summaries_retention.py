from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from tests.yuko.fakes import FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft, TurnRequest
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.retention import PostgresRetentionRepository
from yuko.repositories.summaries import PostgresSummaryRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.recall import RecallService
from yuko.services.retention import RetentionService
from yuko.services.summaries import SummaryService


class StubSummarizer:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def summarize(self, lines: list[str]) -> str:
        self.calls.append(lines)
        return "Підсумок: " + str(len(lines))


UA_DISCUSSION = (
    "Давайте сьогодні глянемо Фрірен",
    "Так, друга серія якраз про іспит магів",
    "Мені зайшов спокійний темп і музика",
    "Після неї хочу щось таке ж тепле",
    "Можна «Мандражну подорож» або «Віолетту»",
    "Потім підкажемо одне одному, якщо зависнемо",
)

UA_GROUP_TALK_WITH_YUKO = (
    "Юко, давайте сьогодні глянемо Фрірен",
    "Так, друга серія якраз про іспит магів",
    "Мені зайшов спокійний темп і музика",
    "Юко, що порадиш після неї?",
    "Можна «Мандражну подорож» або «Віолетту»",
    "Після Фрірен хочу щось таке ж тепле",
)


async def _seed_messages(
    messages: PostgresMessageRepository,
    contents: list[str] | tuple[str, ...],
    *,
    chat_id: int = -10,
    user_id: int = 7,
    thread_id: int = 0,
) -> list:
    rows = []
    for content in contents:
        rows.append(
            await messages.add(
                chat_id=chat_id,
                thread_id=thread_id,
                user_id=user_id,
                role="user",
                content=content,
            )
        )
    return rows


async def _backdate(sessions, message_ids: list[int], *, minutes: int) -> None:
    async with sessions() as session:
        async with session.begin():
            await session.execute(
                text(
                    "UPDATE messages SET created_at = now() - CAST(:minutes AS integer) * interval '1 minute' "
                    "WHERE id = ANY(:ids)"
                ),
                {"minutes": minutes, "ids": message_ids},
            )


@pytest.mark.asyncio
async def test_live_window_discussion_is_not_summarized_yet(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    stub = StubSummarizer()
    service = SummaryService(messages, summaries, stub, users)
    await _seed_messages(messages, UA_DISCUSSION)
    assert await service.summarize_topic(-10, 0) is False
    assert await summaries.list_for_chat(-10, 0) == []


@pytest.mark.asyncio
async def test_open_group_talk_with_yuko_is_summarized_before_close(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    stub = StubSummarizer()
    service = SummaryService(messages, summaries, stub, users)
    discussion = await _seed_messages(messages, UA_GROUP_TALK_WITH_YUKO)
    await messages.add(
        chat_id=-10,
        thread_id=0,
        user_id=7,
        role="assistant",
        content="Після Фрірен добре зайде «Віолетта Евергарден».",
    )
    assert await service.summarize_topic(-10, 0) is True
    stored = await summaries.list_for_chat(-10, 0)
    open_rows = [item for item in stored if item.kind == "chat_open"]
    assert len(open_rows) == 1
    assert open_rows[0].from_message_id == discussion[0].id
    assert open_rows[0].to_message_id is not None
    assert "Підсумок:" in open_rows[0].summary
    assert await summaries.list_for_chat(-11, 0) == []
    first_len = len(stub.calls[0])
    await messages.add(
        chat_id=-10,
        thread_id=0,
        user_id=7,
        role="user",
        content="Тоді беремо Віолетту на вихідні",
    )
    assert await service.summarize_topic(-10, 0) is True
    updated = [item for item in await summaries.list_for_chat(-10, 0) if item.kind == "chat_open"]
    assert len(updated) == 1
    assert updated[0].id == open_rows[0].id
    assert updated[0].to_message_id is not None
    assert updated[0].to_message_id > open_rows[0].to_message_id
    assert stub.calls[-1] != stub.calls[0]
    assert len(stub.calls[-1]) > first_len
    loaded = await RecallService(
        messages,
        PostgresFactRepository(sessions),
        summaries,
        users,
    ).load(
        TurnRequest(
            chat_id=-10,
            user_id=7,
            chat_type="supergroup",
            thread_id=0,
            text="Юко, про що ми говорили?",
        )
    )
    assert "Підсумок:" in loaded.prompt_block


@pytest.mark.asyncio
async def test_important_discussion_is_summarized_after_it_leaves_the_window(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Іра")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    stub = StubSummarizer()
    service = SummaryService(messages, summaries, stub, users)
    discussion = await _seed_messages(messages, UA_DISCUSSION)
    await messages.add(
        chat_id=-10, thread_id=0, user_id=8, role="user", content="А я ще додивлюсь Мушіші"
    )
    await _seed_messages(messages, ["привіт"] * 30)
    assert await service.summarize_topic(-10, 0) is True
    stored = await summaries.list_for_chat(-10, 0)
    chat_rows = [item for item in stored if item.kind == "chat"]
    assert len(chat_rows) == 1
    assert chat_rows[0].from_message_id == discussion[0].id
    assert chat_rows[0].to_message_id is not None
    assert chat_rows[0].to_message_id < (await messages.recent_in_thread(-10, 0, 1))[0].id
    remaining_live = await messages.recent_in_thread(-10, 0, 30)
    assert all(row.content == "привіт" for row in remaining_live)
    assert any(item.kind == "user" and item.user_id == 7 for item in stored)
    assert await service.summarize_topic(-10, 0) is False


@pytest.mark.asyncio
async def test_greeting_burst_is_not_dumped_into_a_summary(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    service = SummaryService(messages, summaries, StubSummarizer(), users)
    await _seed_messages(messages, ["привіт", "хай", "ок", "дякую"] * 10)
    assert await service.summarize_topic(-10, 0) is False
    assert await summaries.list_for_chat(-10, 0) == []


@pytest.mark.asyncio
async def test_chatter_aimed_at_yuko_is_not_dumped_into_a_summary(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    service = SummaryService(messages, summaries, StubSummarizer(), users)
    await _seed_messages(messages, ["Юко, привіт", "хай", "ок", "дякую"] * 8)
    assert await service.summarize_topic(-10, 0) is False
    assert await summaries.list_for_chat(-10, 0) == []


@pytest.mark.asyncio
async def test_quiet_important_discussion_is_summarized_without_eighty_lines(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    service = SummaryService(messages, summaries, StubSummarizer(), users)
    rows = await _seed_messages(messages, UA_DISCUSSION)
    await _backdate(sessions, [row.id for row in rows], minutes=20)
    assert await service.summarize_topic(-10, 0) is True
    stored = await summaries.list_for_chat(-10, 0)
    assert any("Підсумок:" in item.summary for item in stored if item.kind == "chat")
    assert await summaries.list_for_chat(-11, 0) == []


@pytest.mark.asyncio
async def test_open_yuko_talk_is_finalized_when_the_topic_goes_quiet(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    service = SummaryService(messages, summaries, StubSummarizer(), users)
    rows = await _seed_messages(messages, UA_GROUP_TALK_WITH_YUKO)
    assert await service.summarize_topic(-10, 0) is True
    assert any(item.kind == "chat_open" for item in await summaries.list_for_chat(-10, 0))
    await _backdate(sessions, [row.id for row in rows], minutes=20)
    assert await service.summarize_topic(-10, 0) is True
    stored = await summaries.list_for_chat(-10, 0)
    assert any(item.kind == "chat" for item in stored)
    assert all(item.kind != "chat_open" for item in stored)


@pytest.mark.asyncio
async def test_later_turn_recalls_chat_summary(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    summaries = PostgresSummaryRepository(sessions)
    await summaries.add(
        chat_id=-100,
        thread_id=0,
        kind="chat",
        summary="У кафе домовились дивитися Фрірен і потім взяти тепле фентезі.",
    )
    await summaries.add(
        chat_id=-200,
        thread_id=0,
        kind="chat",
        summary="Інший чат говорив про какао.",
    )
    turns, reply, _intent, _vibe = await build_turns(
        sessions, reply=FakeReply(ReplyDraft(text="Так, Фрірен.", language="uk"))
    )
    result = await turns.handle(turn(text="Юко, про що ми тоді домовились?"))
    assert result.kind == "reply"
    assert "домовились дивитися Фрірен" in reply.last_user_text
    assert "домовились дивитися Фрірен" in reply.last_system
    assert "какао" not in reply.last_user_text


@pytest.mark.asyncio
async def test_recall_keeps_summaries_inside_the_chat(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    facts = PostgresFactRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    await summaries.add(chat_id=-100, thread_id=0, kind="chat", summary="кафе: Фрірен")
    await summaries.add(chat_id=-200, thread_id=0, kind="chat", summary="інший: какао")
    loaded = await RecallService(messages, facts, summaries, users).load(
        TurnRequest(
            chat_id=-100,
            user_id=7,
            chat_type="supergroup",
            thread_id=0,
            text="Юко, що далі?",
        )
    )
    assert "кафе: Фрірен" in loaded.prompt_block
    assert "інший: какао" not in loaded.prompt_block


@pytest.mark.asyncio
async def test_quiet_chat_expires_raw_messages_and_summarizes_important_batch(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    facts = PostgresFactRepository(sessions)
    await facts.upsert(
        user_id=7,
        origin_chat_id=-10,
        key="drink",
        value="matcha",
        sensitivity="ordinary",
        confirmed=True,
    )
    stub = StubSummarizer()
    summary_service = SummaryService(messages, summaries, stub, users)
    rows = await _seed_messages(messages, UA_DISCUSSION)
    short = await messages.add(chat_id=-11, thread_id=0, user_id=7, role="user", content="привіт")
    chatter = await _seed_messages(messages, ["хай", "ок", "дякую", "привіт", "лол"], chat_id=-12)
    fresh = await messages.add(chat_id=-10, thread_id=0, user_id=7, role="user", content="ще тут")
    async with sessions() as session:
        async with session.begin():
            await session.execute(
                text("UPDATE messages SET created_at = now() - interval '31 days' WHERE id <> :fresh"),
                {"fresh": fresh.id},
            )
            await session.execute(
                text("UPDATE facts SET created_at = now() - interval '400 days'")
            )
    retention = RetentionService(
        messages,
        summaries,
        PostgresPendingActionRepository(sessions),
        PostgresRetentionRepository(sessions),
        summary_service,
    )
    result = await retention.run()
    assert result.messages == len(UA_DISCUSSION) + 1 + len(chatter)
    left = await messages.messages_after(-10, 0, 0)
    assert [row.id for row in left] == [fresh.id]
    assert await messages.messages_after(-11, 0, 0) == []
    stored = await summaries.list_for_chat(-10, 0)
    assert any(item.kind == "chat" for item in stored)
    assert await summaries.list_for_chat(-11, 0) == []
    assert await summaries.list_for_chat(-12, 0) == []
    kept = await facts.get(7, -10, "drink")
    assert kept is not None and kept.value == "matcha"
    _ = rows
    _ = short


@pytest.mark.asyncio
async def test_old_summaries_reports_and_pending_actions_expire(sessions) -> None:
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    await summaries.add(chat_id=-10, thread_id=0, kind="chat", summary="old", from_message_id=1, to_message_id=2)
    await summaries.add(chat_id=-10, thread_id=0, kind="chat", summary="new", from_message_id=3, to_message_id=4)
    action = await pending.add(
        kind="menu_action",
        chat_id=-10,
        thread_id=0,
        owner_user_id=7,
        expires_at=datetime.now(timezone.utc) - timedelta(days=3),
        payload={},
    )
    async with sessions() as session:
        async with session.begin():
            await session.execute(text("UPDATE summaries SET created_at = now() - interval '181 days' WHERE summary = 'old'"))
            await session.execute(
                text(
                    """
                    INSERT INTO reports (
                        chat_id, reporter_user_id, reported_user_id, status, created_at
                    ) VALUES (-10, 7, 8, 'open', now() - interval '181 days')
                    """
                )
            )
            await session.execute(
                text(
                    """
                    INSERT INTO warns (chat_id, user_id, username, reason, created_at)
                    VALUES (-10, 8, 'x', 'spam', now() - interval '181 days')
                    """
                )
            )
            await session.execute(
                text(
                    "INSERT INTO feedback (user_id, chat_id, body, created_at) VALUES (7, -10, 'idea', now() - interval '181 days')"
                )
            )
            await session.execute(
                text("INSERT INTO ops_events (kind, chat_id, detail, created_at) VALUES ('note', -10, 'x', now() - interval '31 days')")
            )
            await session.execute(
                text(
                    "INSERT INTO bot_messages (chat_id, message_id, user_id, snippet, created_at) VALUES (-10, 1, 7, 'hi', now() - interval '31 days')"
                )
            )
    retention = RetentionService(
        messages,
        summaries,
        pending,
        PostgresRetentionRepository(sessions),
        SummaryService(messages, summaries, StubSummarizer()),
    )
    result = await retention.run()
    assert result.summaries == 1
    assert result.reports == 1
    assert result.warns == 1
    assert result.feedback == 1
    assert result.ops_events == 1
    assert result.bot_messages == 1
    assert result.pending_actions == 1
    left = await summaries.list_for_chat(-10, 0)
    assert [item.summary for item in left] == ["new"]
    assert await pending.get(action.id) is None
