"""Read the legacy SQLite database or a JSON export of the same tables."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TABLES = (
    "users",
    "facts",
    "menu_items",
    "blocklist_keywords",
    "warns",
    "messages",
    "group_messages",
)


class SourceFormatError(ValueError):
    """Raised when the import source cannot be read."""


@dataclass
class LegacySnapshot:
    users: list[dict[str, Any]] = field(default_factory=list)
    facts: list[dict[str, Any]] = field(default_factory=list)
    menu_items: list[dict[str, Any]] = field(default_factory=list)
    blocklist_keywords: list[dict[str, Any]] = field(default_factory=list)
    warns: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    group_messages: list[dict[str, Any]] = field(default_factory=list)


def parse_time(value: object) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    raw = str(value).strip()
    if not raw:
        return None
    candidate = raw.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        parsed = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(raw.replace("T", " "), fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def decode_embedding(value: object) -> list[float] | None:
    if value is None or value == "":
        return None
    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    if isinstance(value, list):
        try:
            return [float(item) for item in value]
        except (TypeError, ValueError):
            return None
    return None


def as_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _rows_from_sqlite(path: Path) -> LegacySnapshot:
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise SourceFormatError("import source could not be opened") from exc
    connection.row_factory = sqlite3.Row
    snapshot = LegacySnapshot()
    try:
        present = {
            str(row[0])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        for table in TABLES:
            if table not in present:
                continue
            rows = [dict(row) for row in connection.execute(f"SELECT * FROM {table}")]
            setattr(snapshot, table, rows)
    except sqlite3.Error as exc:
        raise SourceFormatError("import source is not a readable SQLite database") from exc
    finally:
        connection.close()
    return snapshot


def _rows_from_json(path: Path) -> LegacySnapshot:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SourceFormatError("import source is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise SourceFormatError("JSON import source must be an object of tables")
    snapshot = LegacySnapshot()
    for table in TABLES:
        rows = payload.get(table, [])
        if rows is None:
            rows = []
        if not isinstance(rows, list):
            raise SourceFormatError(f"JSON table {table} must be a list")
        cleaned: list[dict[str, Any]] = []
        for row in rows:
            if isinstance(row, str) and table == "blocklist_keywords":
                cleaned.append({"keyword": row})
                continue
            if not isinstance(row, dict):
                raise SourceFormatError(f"JSON table {table} must contain objects")
            cleaned.append(row)
        setattr(snapshot, table, cleaned)
    return snapshot


def load_snapshot(path: str | Path) -> LegacySnapshot:
    source = Path(path)
    if not source.is_file():
        raise SourceFormatError("import source was not found")
    header = source.read_bytes()[:16]
    if header.startswith(b"SQLite format 3"):
        return _rows_from_sqlite(source)
    stripped = header.lstrip()
    if source.suffix.lower() == ".json" or stripped.startswith(b"{") or stripped.startswith(b"["):
        return _rows_from_json(source)
    raise SourceFormatError("import source must be a SQLite database or a JSON export")
