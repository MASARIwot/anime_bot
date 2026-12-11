"""Postgres writes used by the one-shot history importer."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.repositories._session import SessionOwner

IMPORT_LOCK_KEY = 87234101


def chat_type_for(chat_id: int) -> str:
    if chat_id > 0:
        return "private"
    if str(chat_id).startswith("-100"):
        return "supergroup"
    return "group"


class PostgresImportRepository(SessionOwner):
    """SQL for cutover import. Callers share one transaction."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def lock(self) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {"key": IMPORT_LOCK_KEY},
            )

    async def already_imported(self, source_kind: str, source_id: str) -> bool:
        async with self.session_scope() as session:
            found = await session.scalar(
                text(
                    """
                    SELECT 1 FROM import_ledger
                    WHERE source_kind = :source_kind AND source_id = :source_id
                    """
                ),
                {"source_kind": source_kind, "source_id": source_id},
            )
            return found is not None

    async def remember(
        self,
        source_kind: str,
        source_id: str,
        target_table: str,
        target_id: int | None,
    ) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO import_ledger (source_kind, source_id, target_table, target_id, imported_at)
                    VALUES (:source_kind, :source_id, :target_table, :target_id, now())
                    ON CONFLICT (source_kind, source_id) DO NOTHING
                    """
                ),
                {
                    "source_kind": source_kind,
                    "source_id": source_id,
                    "target_table": target_table,
                    "target_id": target_id,
                },
            )

    async def ensure_chat(self, chat_id: int) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO chats (
                        chat_id, chat_type, title, is_forum, status,
                        bot_is_admin, can_delete_messages, updated_at
                    ) VALUES (
                        :chat_id, :chat_type, NULL, false, 'active',
                        false, false, now()
                    )
                    ON CONFLICT (chat_id) DO NOTHING
                    """
                ),
                {"chat_id": chat_id, "chat_type": chat_type_for(chat_id)},
            )

    async def ensure_user(self, user_id: int) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO users (user_id, username, opted_out, created_at, updated_at)
                    VALUES (:user_id, NULL, false, now(), now())
                    ON CONFLICT (user_id) DO NOTHING
                    """
                ),
                {"user_id": user_id},
            )

    async def insert_user(self, user_id: int, username: str | None, opted_out: bool) -> int | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO users (
                            user_id, username, opted_out, opted_out_at, created_at, updated_at
                        ) VALUES (
                            :user_id, :username, :opted_out,
                            CASE WHEN :opted_out THEN now() ELSE NULL END,
                            now(), now()
                        )
                        ON CONFLICT (user_id) DO NOTHING
                        RETURNING user_id
                        """
                    ),
                    {"user_id": user_id, "username": username, "opted_out": opted_out},
                )
            ).first()
            return int(row[0]) if row else None

    async def insert_menu_item(self, section: str, name: str, price: str, description: str) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO menu_items (section, name, price, description, updated_at)
                    VALUES (:section, :name, :price, :description, now())
                    ON CONFLICT (section, name) DO UPDATE SET
                        price = EXCLUDED.price,
                        description = EXCLUDED.description,
                        updated_at = now()
                    """
                ),
                {"section": section, "name": name, "price": price, "description": description},
            )

    async def insert_keyword(self, keyword: str) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO blocklist_keywords (keyword, added_by, created_at)
                    VALUES (:keyword, NULL, now())
                    ON CONFLICT (keyword) DO NOTHING
                    """
                ),
                {"keyword": keyword},
            )

    async def insert_fact(
        self,
        *,
        user_id: int,
        key: str,
        value: str,
        updated_at: datetime | None,
    ) -> int | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO facts (
                            user_id, origin_chat_id, scope, key, value, sensitivity,
                            confirmed, created_at, updated_at
                        ) VALUES (
                            :user_id, :origin_chat_id, 'chat', :key, :value, 'ordinary',
                            true, COALESCE(:updated_at, now()), COALESCE(:updated_at, now())
                        )
                        ON CONFLICT (user_id, origin_chat_id, key) DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        "user_id": user_id,
                        "origin_chat_id": user_id,
                        "key": key,
                        "value": value,
                        "updated_at": updated_at,
                    },
                )
            ).first()
            return int(row[0]) if row else None

    async def insert_warn(
        self,
        *,
        chat_id: int,
        user_id: int,
        username: str | None,
        reason: str | None,
        created_at: datetime | None,
    ) -> int:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO warns (
                            chat_id, user_id, username, reason, report_id, created_by, created_at
                        ) VALUES (
                            :chat_id, :user_id, :username, :reason, NULL, NULL, COALESCE(:created_at, now())
                        )
                        RETURNING id
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "user_id": user_id,
                        "username": username,
                        "reason": reason,
                        "created_at": created_at,
                    },
                )
            ).one()
            return int(row[0])

    async def insert_message(
        self,
        *,
        chat_id: int,
        user_id: int,
        role: str,
        content: str,
        embedding: list[float] | None,
        created_at: datetime | None,
    ) -> int:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO messages (
                            chat_id, thread_id, user_id, role, content,
                            telegram_message_id, embedding, created_at
                        ) VALUES (
                            :chat_id, 0, :user_id, :role, :content,
                            NULL, :embedding, COALESCE(:created_at, now())
                        )
                        RETURNING id
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "user_id": user_id,
                        "role": role,
                        "content": content,
                        "embedding": embedding,
                        "created_at": created_at,
                    },
                )
            ).one()
            return int(row[0])

    async def touch_member(self, chat_id: int, user_id: int) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO chat_members (chat_id, user_id, last_seen_at)
                    VALUES (:chat_id, :user_id, now())
                    ON CONFLICT (chat_id, user_id) DO NOTHING
                    """
                ),
                {"chat_id": chat_id, "user_id": user_id},
            )
