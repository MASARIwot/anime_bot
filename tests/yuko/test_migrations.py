from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text

from yuko.db.migrate import downgrade_base, prepare_schema, upgrade_head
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
            assert version == "0006_open_chat_summaries"
            indexes = (
                await connection.execute(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
                )
            ).all()
            index_names = {row[0] for row in indexes}
            assert "ix_messages_chat_thread_created" in index_names
            assert "ix_messages_chat_user_created" in index_names
            assert "ix_watch_tasks_due" in index_names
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
