from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import text

from yuko.importer.service import HistoryImportError, HistoryImporter
from yuko.importer.source import decode_embedding, load_snapshot
from yuko.settings import ConfigLoader

ORIGIN = -100555
USER_ID = 4242
GROUP_CHAT = -100777


def _legacy_db(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            opted_out INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE facts (
            user_id INTEGER NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (user_id, key)
        );
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            chat_id INTEGER,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            embedding BLOB,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE group_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            user_id INTEGER,
            username TEXT,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE menu_items (
            section TEXT NOT NULL,
            name TEXT NOT NULL,
            price TEXT NOT NULL,
            desc TEXT NOT NULL,
            PRIMARY KEY (section, name)
        );
        CREATE TABLE blocklist_keywords (
            keyword TEXT PRIMARY KEY
        );
        CREATE TABLE warns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            reason TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    connection.execute(
        "INSERT INTO users (user_id, username, opted_out) VALUES (?, ?, ?)",
        (USER_ID, "mika", 1),
    )
    connection.execute(
        "INSERT INTO users (user_id, username, opted_out) VALUES (?, ?, ?)",
        (77, "ren", 0),
    )
    connection.execute(
        "INSERT INTO facts (user_id, key, value, updated_at) VALUES (?, ?, ?, ?)",
        (USER_ID, "usual_drink", "matcha", "2026-01-02 03:04:05"),
    )
    connection.execute(
        "INSERT INTO menu_items (section, name, price, desc) VALUES (?, ?, ?, ?)",
        ("tea", "Matcha (ceremonial)", "160", "Premium ceremonial grade"),
    )
    connection.execute("INSERT INTO blocklist_keywords (keyword) VALUES (?)", ("LegacyWord",))
    connection.execute(
        "INSERT INTO warns (user_id, username, reason, created_at) VALUES (?, ?, ?, ?)",
        (USER_ID, "mika", "spam", "2026-02-03 04:05:06"),
    )
    connection.execute(
        """
        INSERT INTO messages (user_id, chat_id, role, content, embedding, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (USER_ID, GROUP_CHAT, "user", "привіт з групи", json.dumps([0.25, 0.5]).encode("utf-8"), "2026-03-04 05:06:07"),
    )
    connection.execute(
        """
        INSERT INTO messages (user_id, chat_id, role, content, embedding, created_at)
        VALUES (?, NULL, ?, ?, NULL, ?)
        """,
        (USER_ID, "user", "без чату", "2026-03-04 05:06:08"),
    )
    connection.execute(
        """
        INSERT INTO messages (user_id, chat_id, role, content, embedding, created_at)
        VALUES (?, ?, ?, ?, NULL, ?)
        """,
        (77, USER_ID, "assistant", "приватна відповідь", "2026-03-04 05:06:09"),
    )
    connection.execute(
        "INSERT INTO group_messages (chat_id, user_id, username, text, created_at) VALUES (?, ?, ?, ?, ?)",
        (GROUP_CHAT, USER_ID, "mika", "груповий рядок", "2026-03-05 06:07:08"),
    )
    connection.execute(
        "INSERT INTO group_messages (chat_id, user_id, username, text, created_at) VALUES (?, ?, ?, ?, ?)",
        (GROUP_CHAT, None, "anon", "без автора", "2026-03-05 06:07:09"),
    )
    connection.commit()
    connection.close()


def _config(monkeypatch: pytest.MonkeyPatch, origin: str | None = str(ORIGIN)) -> ConfigLoader:
    if origin is None:
        monkeypatch.delenv("IMPORT_ORIGIN_CHAT_ID", raising=False)
    else:
        monkeypatch.setenv("IMPORT_ORIGIN_CHAT_ID", origin)
    return ConfigLoader.from_environment(_env_file=None)


async def _counts(sessions) -> dict[str, int]:
    tables = ("users", "menu_items", "blocklist_keywords", "warns", "facts", "messages", "import_ledger", "chats")
    async with sessions() as session:
        result = {}
        for table in tables:
            result[table] = int(await session.scalar(text(f"SELECT COUNT(*) FROM {table}")) or 0)
        return result


@pytest.mark.asyncio
async def test_sqlite_import_maps_origin_and_skips_messages_without_chat(
    sessions, settings: ConfigLoader, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "yuko.db"
    _legacy_db(source)
    config = _config(monkeypatch)
    result = await HistoryImporter(config, sessions).run(str(source))

    assert result.users == 2
    assert result.menu_items == 1
    assert result.blocklist_keywords == 1
    assert result.warns == 1
    assert result.facts == 1
    assert result.messages == 3
    assert result.skipped_messages == 2

    async with sessions() as session:
        user = (
            await session.execute(
                text("SELECT username, opted_out FROM users WHERE user_id = :user_id"),
                {"user_id": USER_ID},
            )
        ).one()
        assert user.username == "mika"
        assert user.opted_out is True

        fact = (
            await session.execute(
                text(
                    """
                    SELECT origin_chat_id, scope, sensitivity, confirmed, value
                    FROM facts WHERE user_id = :user_id AND key = 'usual_drink'
                    """
                ),
                {"user_id": USER_ID},
            )
        ).one()
        assert fact.origin_chat_id == USER_ID
        assert fact.scope == "chat"
        assert fact.sensitivity == "ordinary"
        assert fact.confirmed is True
        assert fact.value == "matcha"

        warn = (
            await session.execute(
                text("SELECT chat_id, username, reason, created_by, report_id FROM warns")
            )
        ).one()
        assert warn.chat_id == ORIGIN
        assert warn.username == "mika"
        assert warn.reason == "spam"
        assert warn.created_by is None
        assert warn.report_id is None

        menu = (
            await session.execute(
                text("SELECT price, description FROM menu_items WHERE section = 'tea'")
            )
        ).one()
        assert menu.price == "160"
        assert menu.description == "Premium ceremonial grade"

        keyword = await session.scalar(
            text("SELECT keyword FROM blocklist_keywords WHERE keyword = 'legacyword'")
        )
        assert keyword == "legacyword"

        messages = (
            await session.execute(text("SELECT chat_id, content, embedding FROM messages ORDER BY content"))
        ).all()
        contents = {row.content for row in messages}
        assert contents == {"привіт з групи", "приватна відповідь", "груповий рядок"}
        assert all(row.chat_id in {GROUP_CHAT, USER_ID} for row in messages)
        embedded = next(row for row in messages if row.content == "привіт з групи")
        assert list(embedded.embedding) == [0.25, 0.5]
        assert "без чату" not in contents

        private_chat = await session.scalar(
            text("SELECT chat_type FROM chats WHERE chat_id = :chat_id"),
            {"chat_id": USER_ID},
        )
        assert private_chat == "private"
        origin_type = await session.scalar(
            text("SELECT chat_type FROM chats WHERE chat_id = :chat_id"),
            {"chat_id": ORIGIN},
        )
        assert origin_type == "supergroup"


@pytest.mark.asyncio
async def test_repeat_import_does_not_duplicate_rows(
    sessions, settings: ConfigLoader, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "yuko.db"
    _legacy_db(source)
    config = _config(monkeypatch)
    importer = HistoryImporter(config, sessions)
    await importer.run(str(source))
    first = await _counts(sessions)
    second = await importer.run(str(source))
    again = await _counts(sessions)

    assert second.users == 0
    assert second.menu_items == 0
    assert second.blocklist_keywords == 0
    assert second.warns == 0
    assert second.facts == 0
    assert second.messages == 0
    assert again == first
    assert first["users"] == 2
    assert first["warns"] == 1
    assert first["facts"] == 1
    assert first["messages"] == 3
    assert first["menu_items"] == 1


@pytest.mark.asyncio
async def test_missing_origin_stops_before_writes(
    sessions, settings: ConfigLoader, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "yuko.db"
    _legacy_db(source)
    config = _config(monkeypatch, origin=None)
    assert config.import_origin_chat_id is None
    with pytest.raises(HistoryImportError, match="IMPORT_ORIGIN_CHAT_ID"):
        await HistoryImporter(config, sessions).run(str(source))
    counts = await _counts(sessions)
    assert counts["users"] == 0
    assert counts["warns"] == 0
    assert counts["facts"] == 0
    assert counts["messages"] == 0


@pytest.mark.asyncio
async def test_json_export_imports_the_same_tables(
    sessions, settings: ConfigLoader, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "export.json"
    source.write_text(
        json.dumps(
            {
                "users": [{"user_id": 9, "username": "aki", "opted_out": 0}],
                "facts": [{"user_id": 9, "key": "note", "value": "likes hojicha"}],
                "menu_items": [{"section": "cold", "name": "Iced Latte", "price": "105", "desc": "350ml"}],
                "blocklist_keywords": ["Phrase One"],
                "warns": [{"id": 3, "user_id": 9, "username": "aki", "reason": "noise"}],
                "messages": [
                    {"id": 1, "user_id": 9, "chat_id": -42, "role": "user", "content": "hello"},
                    {"id": 2, "user_id": 9, "chat_id": None, "role": "user", "content": "orphan"},
                ],
                "group_messages": [],
            }
        ),
        encoding="utf-8",
    )
    config = _config(monkeypatch)
    result = await HistoryImporter(config, sessions).run(str(source))
    assert result.users == 1
    assert result.facts == 1
    assert result.messages == 1
    assert result.skipped_messages == 1
    async with sessions() as session:
        fact = (
            await session.execute(text("SELECT origin_chat_id, scope, sensitivity FROM facts WHERE user_id = 9"))
        ).one()
        assert fact.origin_chat_id == 9
        assert fact.scope == "chat"
        assert fact.sensitivity == "ordinary"
        chat_id = await session.scalar(text("SELECT chat_id FROM messages"))
        assert chat_id == -42
        warn_chat = await session.scalar(text("SELECT chat_id FROM warns"))
        assert warn_chat == ORIGIN

    again = await HistoryImporter(config, sessions).run(str(source))
    assert again.messages == 0
    assert again.warns == 0
    counts = await _counts(sessions)
    assert counts["messages"] == 1
    assert counts["warns"] == 1
    assert counts["facts"] == 1


@pytest.mark.asyncio
async def test_import_logs_omit_secrets_and_bodies(
    sessions, settings: ConfigLoader, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    source = tmp_path / "yuko.db"
    _legacy_db(source)
    config = _config(monkeypatch)
    with caplog.at_level(logging.INFO):
        await HistoryImporter(config, sessions).run(str(source))
    logged = caplog.text
    assert config.bot_token not in logged
    assert config.openai_api_key not in logged
    assert "matcha" not in logged
    assert "привіт з групи" not in logged
    assert "history import finished" in logged


def test_json_embedding_round_trip() -> None:
    assert decode_embedding(json.dumps([1, 2.5]).encode("utf-8")) == [1.0, 2.5]
    assert decode_embedding([0.1, 0.2]) == [0.1, 0.2]
    assert decode_embedding(b"not-json") is None


def test_load_snapshot_rejects_unknown_format(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("not a database", encoding="utf-8")
    with pytest.raises(Exception, match="SQLite database or a JSON export"):
        load_snapshot(path)
