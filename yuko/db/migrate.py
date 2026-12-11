"""Run Alembic migrations. This is the only schema change path."""

from __future__ import annotations

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from yuko.db.blocklist_seed import DEFAULT_BLOCKLIST
from yuko.settings import normalize_database_url

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def alembic_config(database_url: str) -> Config:
    url = normalize_database_url(database_url)
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.set_main_option("prepend_sys_path", str(Path(__file__).resolve().parents[2]))
    config.set_main_option("path_separator", "os")
    return config


def upgrade_head(database_url: str) -> None:
    """Apply migrations up to head. Safe to call from a worker thread."""
    command.upgrade(alembic_config(database_url), "head")


def downgrade_base(database_url: str) -> None:
    command.downgrade(alembic_config(database_url), "base")


async def run_migrations(database_url: str) -> None:
    """Run Alembic migrations, then seed the blocklist when it is empty."""
    await asyncio.to_thread(upgrade_head, database_url)


async def seed_blocklist_if_empty(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        count = await connection.scalar(text("SELECT COUNT(*) FROM blocklist_keywords"))
        if count:
            return
        for keyword in DEFAULT_BLOCKLIST:
            await connection.execute(
                text(
                    "INSERT INTO blocklist_keywords (keyword, added_by, created_at) "
                    "VALUES (:keyword, NULL, now()) ON CONFLICT (keyword) DO NOTHING"
                ),
                {"keyword": keyword},
            )


async def prepare_schema(engine: AsyncEngine, database_url: str) -> None:
    await run_migrations(database_url)
    await seed_blocklist_if_empty(engine)
