"""SQLite persistence layer (aiosqlite). Replaces the old per-file JSON storage."""

import json
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from services.coffee_data import DEFAULT_MENU
from services.moderation_data import DEFAULT_KEYWORDS

DATA_DIR = Path("data")
DB_PATH = DATA_DIR / "yuko.db"

HISTORY_MAX = 20  # messages (10 exchanges) kept per user for short-term context
CHAT_LOG_MAX = 30  # recent group messages fed as context

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    opted_out INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS facts (
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    chat_id INTEGER,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    embedding BLOB,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user_id);

CREATE TABLE IF NOT EXISTS group_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    user_id INTEGER,
    username TEXT,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_group_messages_chat ON group_messages(chat_id);

CREATE TABLE IF NOT EXISTS menu_items (
    section TEXT NOT NULL,
    name TEXT NOT NULL,
    price TEXT NOT NULL,
    desc TEXT NOT NULL,
    PRIMARY KEY (section, name)
);

CREATE TABLE IF NOT EXISTS blocklist_keywords (
    keyword TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS warns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_warns_user ON warns(user_id);
"""


async def init_db() -> None:
    """Create schema and seed default menu/blocklist if the DB is empty."""
    DATA_DIR.mkdir(exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(_SCHEMA)
        await db.commit()

        async with db.execute("SELECT COUNT(*) FROM menu_items") as cur:
            row = await cur.fetchone()
            if row and row[0] == 0:
                for section, items in DEFAULT_MENU.items():
                    for name, info in items.items():
                        await db.execute(
                            "INSERT INTO menu_items (section, name, price, desc) VALUES (?, ?, ?, ?)",
                            (section, name, info["price"], info["desc"]),
                        )

        async with db.execute("SELECT COUNT(*) FROM blocklist_keywords") as cur:
            row = await cur.fetchone()
            if row and row[0] == 0:
                await db.executemany(
                    "INSERT OR IGNORE INTO blocklist_keywords (keyword) VALUES (?)",
                    [(kw,) for kw in DEFAULT_KEYWORDS],
                )

        await db.commit()


@asynccontextmanager
async def get_db():
    DATA_DIR.mkdir(exist_ok=True)
    db = await aiosqlite.connect(DB_PATH)
    try:
        yield db
    finally:
        await db.close()


def pack_embedding(vector: list[float]) -> bytes:
    return json.dumps(vector).encode("utf-8")


def unpack_embedding(blob: bytes) -> list[float]:
    return json.loads(blob.decode("utf-8"))
