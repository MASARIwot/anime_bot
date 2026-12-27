from __future__ import annotations

import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from yuko.db.migrate import prepare_schema
from yuko.db.pool import create_engine, create_session_factory, dispose_engine
from yuko.settings import ConfigLoader, normalize_database_url
from yuko.telegram.media import recent_media_cache

REQUIRED_ENV = {
    "BOT_TOKEN": "test-bot-token",
    "OPENAI_API_KEY": "sk-test",
    "ADMIN_IDS": "1001,1002",
    "MODERATION_CHAT_ID": "-2001",
    "MAINTENANCE_CHAT_ID": "-2002",
    "ALARM_CHAT_ID": "-2003",
}


def database_url() -> str:
    raw = os.environ.get("DATABASE_URL")
    if not raw:
        pytest.fail("DATABASE_URL must point at a real Postgres database for repository tests")
    return normalize_database_url(raw)


@pytest.fixture(autouse=True)
def reset_recent_media_cache():
    """The recent-media cache is process-global; clear it between tests."""
    recent_media_cache().clear()
    yield


@pytest.fixture
def yuko_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in REQUIRED_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("DATABASE_URL", database_url())
    monkeypatch.delenv("FEEDBACK_CHAT_ID", raising=False)
    monkeypatch.delenv("CHAT_MODEL", raising=False)
    monkeypatch.delenv("CLASSIFY_MODEL", raising=False)
    monkeypatch.delenv("TRANSLATE_MODEL", raising=False)
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    for key in ("MODEL_TIMEOUT_SECONDS", "MODEL_MAX_RETRIES", "AGENT_DEADLINE_SECONDS"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def settings(yuko_env: None) -> ConfigLoader:
    return ConfigLoader.from_environment(_env_file=None)


@pytest.fixture
async def engine(settings: ConfigLoader) -> AsyncEngine:
    engine = create_engine(settings)
    await prepare_schema(engine, settings.database_url)
    yield engine
    await dispose_engine(engine)


@pytest.fixture
async def sessions(engine: AsyncEngine):
    async with engine.begin() as connection:
        await connection.execute(
            text(
                """
                TRUNCATE TABLE
                    metric_hourly, metric_minute, metric_samples,
                    telegraph_pages, telegraph_account,
                    gap_signals, media_files, prompt_rules, ops_events, feedback, menu_items,
                    moderation_actions, warns, reports, blocklist_keywords,
                    work_items, watch_runs, watch_tasks, pending_actions, summaries, facts,
                    bot_messages, messages, chat_members, users, chats,
                    deletable_messages, import_ledger
                RESTART IDENTITY CASCADE
                """
            )
        )
    return create_session_factory(engine)
