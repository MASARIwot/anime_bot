"""Import menu, blocklist, warns, users, facts, and chat-scoped messages."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.importer.source import (
    SourceFormatError,
    as_int,
    decode_embedding,
    load_snapshot,
    parse_time,
)
from yuko.repositories.imports import PostgresImportRepository
from yuko.settings import ConfigLoader

logger = logging.getLogger(__name__)


class HistoryImportError(RuntimeError):
    """Raised when a cutover import cannot finish."""


@dataclass(frozen=True, slots=True)
class ImportResult:
    users: int
    menu_items: int
    blocklist_keywords: int
    warns: int
    facts: int
    messages: int
    skipped_messages: int

    def summary(self) -> str:
        return (
            f"users={self.users} menu_items={self.menu_items} "
            f"blocklist_keywords={self.blocklist_keywords} warns={self.warns} "
            f"facts={self.facts} messages={self.messages} "
            f"skipped_messages={self.skipped_messages}"
        )


def _source_id(row: dict, index: int) -> str:
    if row.get("id") is not None and str(row.get("id")).strip() != "":
        return str(row["id"])
    return f"row:{index}"


def _text(value: object) -> str | None:
    if value is None:
        return None
    return str(value)


class HistoryImporter:
    """Cutover tool. Configuration comes from the injected loader."""

    def __init__(
        self,
        config: ConfigLoader,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._config = config
        self._sessions = session_factory

    async def run(self, source_path: str | None = None) -> ImportResult:
        origin = self._config.import_origin_chat_id
        if origin is None or origin == 0:
            raise HistoryImportError(
                "IMPORT_ORIGIN_CHAT_ID is required so imported warns are attached to the café chat"
            )
        path = source_path or self._config.import_source_path
        try:
            snapshot = load_snapshot(path)
        except SourceFormatError as exc:
            raise HistoryImportError(str(exc)) from exc

        users = menu_items = keywords = warns = facts = messages = skipped = 0

        async with self._sessions() as session:
            async with session.begin():
                store = PostgresImportRepository(self._sessions, session)
                await store.lock()
                await store.ensure_chat(origin)

                for index, row in enumerate(snapshot.users):
                    user_id = as_int(row.get("user_id"))
                    if user_id is None:
                        continue
                    key = str(user_id)
                    if await store.already_imported("users", key):
                        continue
                    opted_out = bool(as_int(row.get("opted_out")) or row.get("opted_out") is True)
                    inserted = await store.insert_user(user_id, _text(row.get("username")), opted_out)
                    await store.remember("users", key, "users", user_id)
                    if inserted is not None:
                        users += 1

                for index, row in enumerate(snapshot.menu_items):
                    section = _text(row.get("section"))
                    name = _text(row.get("name"))
                    price = _text(row.get("price"))
                    if not section or not name or price is None:
                        continue
                    description = _text(row.get("desc") if row.get("desc") is not None else row.get("description")) or ""
                    key = f"{section}\n{name}"
                    if await store.already_imported("menu_items", key):
                        continue
                    await store.insert_menu_item(section, name, price, description)
                    await store.remember("menu_items", key, "menu_items", None)
                    menu_items += 1

                for index, row in enumerate(snapshot.blocklist_keywords):
                    raw = row.get("keyword")
                    if raw is None:
                        continue
                    keyword = str(raw).strip().lower()
                    if not keyword:
                        continue
                    if await store.already_imported("blocklist_keywords", keyword):
                        continue
                    await store.insert_keyword(keyword)
                    await store.remember("blocklist_keywords", keyword, "blocklist_keywords", None)
                    keywords += 1

                for index, row in enumerate(snapshot.facts):
                    user_id = as_int(row.get("user_id"))
                    key_name = _text(row.get("key"))
                    value = _text(row.get("value"))
                    if user_id is None or not key_name or value is None:
                        continue
                    key = f"{user_id}:{key_name}"
                    if await store.already_imported("facts", key):
                        continue
                    await store.ensure_user(user_id)
                    await store.ensure_chat(user_id)
                    fact_id = await store.insert_fact(
                        user_id=user_id,
                        key=key_name,
                        value=value,
                        updated_at=parse_time(row.get("updated_at")),
                    )
                    await store.remember("facts", key, "facts", fact_id)
                    if fact_id is not None:
                        facts += 1

                for index, row in enumerate(snapshot.warns):
                    user_id = as_int(row.get("user_id"))
                    if user_id is None:
                        continue
                    key = _source_id(row, index)
                    if await store.already_imported("warns", key):
                        continue
                    await store.ensure_user(user_id)
                    warn_id = await store.insert_warn(
                        chat_id=origin,
                        user_id=user_id,
                        username=_text(row.get("username")),
                        reason=_text(row.get("reason")),
                        created_at=parse_time(row.get("created_at")),
                    )
                    await store.remember("warns", key, "warns", warn_id)
                    warns += 1

                for index, row in enumerate(snapshot.messages):
                    chat_id = as_int(row.get("chat_id"))
                    if chat_id is None or chat_id == 0:
                        skipped += 1
                        continue
                    user_id = as_int(row.get("user_id"))
                    role = _text(row.get("role"))
                    content = _text(row.get("content"))
                    if user_id is None or role not in {"user", "assistant"} or content is None:
                        skipped += 1
                        continue
                    key = _source_id(row, index)
                    if await store.already_imported("messages", key):
                        continue
                    await store.ensure_user(user_id)
                    await store.ensure_chat(chat_id)
                    message_id = await store.insert_message(
                        chat_id=chat_id,
                        user_id=user_id,
                        role=role,
                        content=content,
                        embedding=decode_embedding(row.get("embedding")),
                        created_at=parse_time(row.get("created_at")),
                    )
                    await store.touch_member(chat_id, user_id)
                    await store.remember("messages", key, "messages", message_id)
                    messages += 1

                for index, row in enumerate(snapshot.group_messages):
                    chat_id = as_int(row.get("chat_id"))
                    if chat_id is None or chat_id == 0:
                        skipped += 1
                        continue
                    user_id = as_int(row.get("user_id"))
                    content = _text(row.get("text") if row.get("text") is not None else row.get("content"))
                    if user_id is None or content is None:
                        skipped += 1
                        continue
                    key = _source_id(row, index)
                    if await store.already_imported("group_messages", key):
                        continue
                    await store.ensure_user(user_id)
                    await store.ensure_chat(chat_id)
                    message_id = await store.insert_message(
                        chat_id=chat_id,
                        user_id=user_id,
                        role="user",
                        content=content,
                        embedding=None,
                        created_at=parse_time(row.get("created_at")),
                    )
                    await store.touch_member(chat_id, user_id)
                    await store.remember("group_messages", key, "messages", message_id)
                    messages += 1

        result = ImportResult(
            users=users,
            menu_items=menu_items,
            blocklist_keywords=keywords,
            warns=warns,
            facts=facts,
            messages=messages,
            skipped_messages=skipped,
        )
        logger.info("history import finished %s", result.summary())
        return result
