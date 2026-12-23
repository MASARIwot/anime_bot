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
            assert version == "0008_work_items"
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
