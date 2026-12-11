from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.retention import PostgresRetentionRepository
from yuko.repositories.summaries import PostgresSummaryRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.retention import RetentionService
from yuko.services.summaries import SummaryService


class StubSummarizer:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def summarize(self, lines: list[str]) -> str:
        self.calls.append(lines)
        return "summary of " + str(len(lines))


async def _seed_messages(messages: PostgresMessageRepository, count: int, *, chat_id: int = -10, user_id: int = 7) -> list:
    users = None
    rows = []
    for index in range(count):
        rows.append(
            await messages.add(
                chat_id=chat_id,
                thread_id=0,
                user_id=user_id,
                role="user",
                content=f"line {index}",
            )
        )
    return rows


@pytest.mark.asyncio
async def test_summary_runs_at_threshold_and_keeps_recent_window(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    messages = PostgresMessageRepository(sessions)
    summaries = PostgresSummaryRepository(sessions)
    stub = StubSummarizer()
    service = SummaryService(messages, summaries, stub, users)
    await _seed_messages(messages, 79)
    assert await service.summarize_topic(-10, 0) is False
    await messages.add(chat_id=-10, thread_id=0, user_id=7, role="user", content="line 79")
    assert await service.summarize_topic(-10, 0) is True
    stored = await summaries.list_for_chat(-10, 0)
    chat_rows = [item for item in stored if item.kind == "chat"]
    assert len(chat_rows) == 1
    assert chat_rows[0].from_message_id is not None
    assert chat_rows[0].to_message_id is not None
    remaining = await messages.messages_after(-10, 0, 0)
    assert len(remaining) == 80
    assert any(item.kind == "user" and item.user_id == 7 for item in stored)
    assert await service.summarize_topic(-10, 0) is False


@pytest.mark.asyncio
async def test_quiet_chat_expires_raw_messages_and_summarizes_long_batch(sessions) -> None:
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
    rows = await _seed_messages(messages, 6)
    short = await messages.add(chat_id=-11, thread_id=0, user_id=7, role="user", content="alone")
    fresh = await messages.add(chat_id=-10, thread_id=0, user_id=7, role="user", content="fresh")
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
    assert result.messages == 7
    left = await messages.messages_after(-10, 0, 0)
    assert [row.id for row in left] == [fresh.id]
    assert await messages.messages_after(-11, 0, 0) == []
    stored = await summaries.list_for_chat(-10, 0)
    assert any(item.kind == "chat" for item in stored)
    assert await summaries.list_for_chat(-11, 0) == []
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
