from __future__ import annotations

import asyncio

import pytest
from alembic import command
from sqlalchemy import text

from yuko.db.migrate import alembic_config, downgrade_base, prepare_schema, upgrade_head
from yuko.db.pool import create_engine, dispose_engine
from yuko.settings import ConfigLoader

EXPECTED_TABLES = {
    "chats",
    "users",
    "chat_members",
    "messages",
    "bot_messages",
    "facts",
    "summaries",
    "pending_actions",
    "watch_tasks",
    "watch_runs",
    "work_items",
    "blocklist_keywords",
    "reports",
    "warns",
    "moderation_actions",
    "menu_items",
    "feedback",
    "ops_events",
    "prompt_rules",
    "media_files",
    "deletable_messages",
    "import_ledger",
    "gap_signals",
    "metric_samples",
    "metric_minute",
    "metric_hourly",
    "telegraph_account",
    "telegraph_pages",
}


@pytest.mark.asyncio
async def test_migrations_create_schema_and_are_idempotent(settings: ConfigLoader) -> None:
    engine = create_engine(settings)
    try:
        await asyncio.to_thread(downgrade_base, settings.database_url)
        await asyncio.to_thread(upgrade_head, settings.database_url)
        await asyncio.to_thread(upgrade_head, settings.database_url)
        async with engine.connect() as connection:
            rows = (
                await connection.execute(
                    text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                    )
                )
            ).all()
            names = {row[0] for row in rows}
            assert EXPECTED_TABLES <= names
            version = await connection.scalar(text("SELECT version_num FROM alembic_version"))
            assert version == "0011_telegraph_docs"
            indexes = (
                await connection.execute(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
                )
            ).all()
            index_names = {row[0] for row in indexes}
            assert "ix_messages_chat_thread_created" in index_names
            assert "ix_messages_chat_user_created" in index_names
            assert "ix_watch_tasks_due" in index_names
            assert "ix_work_items_chat_thread" in index_names
            assert "ix_work_items_due_reminder" in index_names
            due_columns = (
                await connection.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'work_items' "
                        "AND column_name IN ('due_at', 'due_has_time', 'due_reminded_at')"
                    )
                )
            ).scalars().all()
            assert set(due_columns) == {"due_at", "due_has_time", "due_reminded_at"}
        await prepare_schema(engine, settings.database_url)
        async with engine.connect() as connection:
            count = await connection.scalar(text("SELECT COUNT(*) FROM blocklist_keywords"))
            assert count and count > 0
            sample = await connection.scalar(
                text("SELECT keyword FROM blocklist_keywords WHERE keyword = 'блять'")
            )
            assert sample == "блять"
    finally:
        await prepare_schema(engine, settings.database_url)
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_full_text_backfill_marks_only_stored_spreads(settings: ConfigLoader) -> None:
    """Spreads sent before 0007 keep their whole-spread replies after deploy."""
    config = alembic_config(settings.database_url)
    spread = "Розклад таро «що буде»:\n" + "Минуле — Туз Кубків: тепло.\n" * 10
    rows = {
        1: spread,
        2: "Розклад таро — це " + "x" * 182,
        3: "Tarot spread “what next”:\n" + "Past — Ace of Cups: warmth.\n" * 10,
        4: "<b>Минуле — Туз Кубків</b> " + "y" * 300,
    }
    engine = create_engine(settings)
    try:
        await asyncio.to_thread(downgrade_base, settings.database_url)
        await asyncio.to_thread(command.upgrade, config, "0006_open_chat_summaries")
        async with engine.begin() as connection:
            for message_id, snippet in rows.items():
                await connection.execute(
                    text(
                        "INSERT INTO bot_messages (chat_id, message_id, user_id, snippet) "
                        "VALUES (1, :message_id, 7, :snippet)"
                    ),
                    {"message_id": message_id, "snippet": snippet},
                )
        await asyncio.to_thread(upgrade_head, settings.database_url)
        async with engine.connect() as connection:
            marked = (
                await connection.execute(
                    text("SELECT message_id FROM bot_messages WHERE full_text ORDER BY message_id")
                )
            ).scalars().all()
        assert marked == [1, 3]
    finally:
        await asyncio.to_thread(downgrade_base, settings.database_url)
        await prepare_schema(engine, settings.database_url)
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_work_item_due_migration_keeps_existing_rows(settings: ConfigLoader) -> None:
    config = alembic_config(settings.database_url)
    engine = create_engine(settings)
    try:
        await asyncio.to_thread(downgrade_base, settings.database_url)
        await asyncio.to_thread(command.upgrade, config, "0008_work_items")
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO work_items ("
                    "chat_id, thread_id, created_by, visibility, title, status, assignee_user_id"
                    ") VALUES (-100, 0, 7, 'chat', 'молоко', 'open', 7)"
                )
            )
        await asyncio.to_thread(upgrade_head, settings.database_url)
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text("SELECT title, due_at, due_has_time FROM work_items")
                )
            ).one()
            version = await connection.scalar(text("SELECT version_num FROM alembic_version"))
        assert row.title == "молоко"
        assert row.due_at is None
        assert row.due_has_time is False
        assert version == "0011_telegraph_docs"
    finally:
        await asyncio.to_thread(downgrade_base, settings.database_url)
        await prepare_schema(engine, settings.database_url)
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_work_item_reminder_migration_keeps_existing_due_rows(settings: ConfigLoader) -> None:
    config = alembic_config(settings.database_url)
    engine = create_engine(settings)
    try:
        await asyncio.to_thread(downgrade_base, settings.database_url)
        await asyncio.to_thread(command.upgrade, config, "0009_work_item_due")
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO work_items ("
                    "chat_id, thread_id, created_by, visibility, title, status, "
                    "assignee_user_id, due_at, due_has_time"
                    ") VALUES ("
                    "-100, 0, 7, 'chat', 'молоко', 'open', 7, "
                    "'2026-12-27 07:00:00+00', false)"
                )
            )
        await asyncio.to_thread(upgrade_head, settings.database_url)
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text("SELECT title, due_at, due_has_time, due_reminded_at FROM work_items")
                )
            ).one()
            version = await connection.scalar(text("SELECT version_num FROM alembic_version"))
        assert row.title == "молоко"
        assert row.due_at is not None
        assert row.due_has_time is False
        assert row.due_reminded_at is None
        assert version == "0011_telegraph_docs"
    finally:
        await asyncio.to_thread(downgrade_base, settings.database_url)
        await prepare_schema(engine, settings.database_url)
        await dispose_engine(engine)
