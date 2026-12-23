from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.chat import Chat, ChatMember
from yuko.repositories._session import SessionOwner


class ChatRepository(Protocol):
    async def upsert(
        self,
        *,
        chat_id: int,
        chat_type: str,
        title: str | None = None,
        is_forum: bool = False,
        status: str = "active",
        bot_is_admin: bool = False,
        can_delete_messages: bool = False,
        tone: str | None = None,
        language_hint: str | None = None,
    ) -> Chat: ...

    async def get(self, chat_id: int) -> Chat | None: ...

    async def set_membership(
        self,
        chat_id: int,
        *,
        status: str,
        bot_is_admin: bool | None = None,
        can_delete_messages: bool | None = None,
    ) -> Chat | None: ...

    async def touch_member(self, chat_id: int, user_id: int) -> ChatMember: ...

    async def get_member(self, chat_id: int, user_id: int) -> ChatMember | None: ...

    async def list_member_ids(self, chat_id: int) -> list[int]: ...

    async def rewrite_chat_id(self, old_chat_id: int, new_chat_id: int) -> None: ...

    async def chat_ids_for_member(self, user_id: int) -> list[int]: ...


def _chat(row: object) -> Chat:
    data = row._mapping  # type: ignore[attr-defined]
    return Chat(
        chat_id=data["chat_id"],
        chat_type=data["chat_type"],
        title=data["title"],
        is_forum=data["is_forum"],
        status=data["status"],
        bot_is_admin=data["bot_is_admin"],
        can_delete_messages=data["can_delete_messages"],
        tone=data["tone"],
        language_hint=data["language_hint"],
        joined_at=data["joined_at"],
        left_at=data["left_at"],
        updated_at=data["updated_at"],
    )


def _member(row: object) -> ChatMember:
    data = row._mapping  # type: ignore[attr-defined]
    return ChatMember(
        chat_id=data["chat_id"],
        user_id=data["user_id"],
        last_seen_at=data["last_seen_at"],
    )


class PostgresChatRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def upsert(
        self,
        *,
        chat_id: int,
        chat_type: str,
        title: str | None = None,
        is_forum: bool = False,
        status: str = "active",
        bot_is_admin: bool = False,
        can_delete_messages: bool = False,
        tone: str | None = None,
        language_hint: str | None = None,
    ) -> Chat:
        sql = text(
            """
            INSERT INTO chats (
                chat_id, chat_type, title, is_forum, status, bot_is_admin,
                can_delete_messages, tone, language_hint, joined_at, updated_at
            ) VALUES (
                :chat_id, :chat_type, :title, :is_forum, :status, :bot_is_admin,
                :can_delete_messages, :tone, :language_hint, now(), now()
            )
            ON CONFLICT (chat_id) DO UPDATE SET
                chat_type = EXCLUDED.chat_type,
                title = EXCLUDED.title,
                is_forum = EXCLUDED.is_forum,
                status = EXCLUDED.status,
                bot_is_admin = EXCLUDED.bot_is_admin,
                can_delete_messages = EXCLUDED.can_delete_messages,
                tone = COALESCE(EXCLUDED.tone, chats.tone),
                language_hint = COALESCE(EXCLUDED.language_hint, chats.language_hint),
                left_at = CASE WHEN EXCLUDED.status = 'active' THEN NULL ELSE chats.left_at END,
                updated_at = now()
            RETURNING *
            """
        )
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    sql,
                    {
                        "chat_id": chat_id,
                        "chat_type": chat_type,
                        "title": title,
                        "is_forum": is_forum,
                        "status": status,
                        "bot_is_admin": bot_is_admin,
                        "can_delete_messages": can_delete_messages,
                        "tone": tone,
                        "language_hint": language_hint,
                    },
                )
            ).one()
            return _chat(row)

    async def get(self, chat_id: int) -> Chat | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(text("SELECT * FROM chats WHERE chat_id = :chat_id"), {"chat_id": chat_id})
            ).first()
            return _chat(row) if row else None

    async def set_membership(
        self,
        chat_id: int,
        *,
        status: str,
        bot_is_admin: bool | None = None,
        can_delete_messages: bool | None = None,
    ) -> Chat | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE chats SET
                            status = :status,
                            bot_is_admin = COALESCE(:bot_is_admin, bot_is_admin),
                            can_delete_messages = COALESCE(:can_delete_messages, can_delete_messages),
                            left_at = CASE WHEN :status = 'active' THEN NULL ELSE now() END,
                            updated_at = now()
                        WHERE chat_id = :chat_id
                        RETURNING *
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "status": status,
                        "bot_is_admin": bot_is_admin,
                        "can_delete_messages": can_delete_messages,
                    },
                )
            ).first()
            return _chat(row) if row else None

    async def touch_member(self, chat_id: int, user_id: int) -> ChatMember:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO chat_members (chat_id, user_id, last_seen_at)
                        VALUES (:chat_id, :user_id, now())
                        ON CONFLICT (chat_id, user_id) DO UPDATE SET last_seen_at = now()
                        RETURNING *
                        """
                    ),
                    {"chat_id": chat_id, "user_id": user_id},
                )
            ).one()
            return _member(row)

    async def get_member(self, chat_id: int, user_id: int) -> ChatMember | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT * FROM chat_members WHERE chat_id = :chat_id AND user_id = :user_id"
                    ),
                    {"chat_id": chat_id, "user_id": user_id},
                )
            ).first()
            return _member(row) if row else None

    async def list_member_ids(self, chat_id: int) -> list[int]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT user_id FROM chat_members WHERE chat_id = :chat_id ORDER BY user_id"),
                    {"chat_id": chat_id},
                )
            ).all()
            return [int(row[0]) for row in rows]

    async def chat_ids_for_member(self, user_id: int) -> list[int]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT chat_id FROM chat_members WHERE user_id = :user_id"),
                    {"user_id": user_id},
                )
            ).all()
            return [int(row[0]) for row in rows]

    async def rewrite_chat_id(self, old_chat_id: int, new_chat_id: int) -> None:
        """Move stored rows from a group id onto the supergroup id."""
        if old_chat_id == new_chat_id:
            return
        async with self.session_scope() as session:
            await _rewrite_chat_id(session, old_chat_id, new_chat_id)


async def _rewrite_chat_id(session: AsyncSession, old_id: int, new_id: int) -> None:
    old = (
        await session.execute(text("SELECT * FROM chats WHERE chat_id = :id"), {"id": old_id})
    ).first()
    new = (
        await session.execute(text("SELECT * FROM chats WHERE chat_id = :id"), {"id": new_id})
    ).first()
    if old is None:
        if new is not None:
            await session.execute(
                text("UPDATE chats SET chat_type = 'supergroup', updated_at = now() WHERE chat_id = :id"),
                {"id": new_id},
            )
        return

    if new is None:
        await session.execute(
            text(
                "UPDATE chats SET chat_id = :new_id, chat_type = 'supergroup', updated_at = now() "
                "WHERE chat_id = :old_id"
            ),
            {"new_id": new_id, "old_id": old_id},
        )
    else:
        await session.execute(
            text(
                """
                UPDATE chats SET
                    chat_type = 'supergroup',
                    title = COALESCE(chats.title, old.title),
                    is_forum = chats.is_forum OR old.is_forum,
                    bot_is_admin = chats.bot_is_admin OR old.bot_is_admin,
                    can_delete_messages = chats.can_delete_messages OR old.can_delete_messages,
                    tone = COALESCE(chats.tone, old.tone),
                    language_hint = COALESCE(chats.language_hint, old.language_hint),
                    updated_at = now()
                FROM chats AS old
                WHERE chats.chat_id = :new_id AND old.chat_id = :old_id
                """
            ),
            {"new_id": new_id, "old_id": old_id},
        )

    await session.execute(
        text(
            """
            UPDATE chat_members AS dest
            SET last_seen_at = GREATEST(dest.last_seen_at, src.last_seen_at)
            FROM chat_members AS src
            WHERE src.chat_id = :old_id
              AND dest.chat_id = :new_id
              AND dest.user_id = src.user_id
            """
        ),
        {"old_id": old_id, "new_id": new_id},
    )
    await session.execute(
        text(
            """
            DELETE FROM chat_members AS src
            WHERE src.chat_id = :old_id
              AND EXISTS (
                SELECT 1 FROM chat_members AS dest
                WHERE dest.chat_id = :new_id AND dest.user_id = src.user_id
              )
            """
        ),
        {"old_id": old_id, "new_id": new_id},
    )
    await session.execute(
        text("UPDATE chat_members SET chat_id = :new_id WHERE chat_id = :old_id"),
        {"old_id": old_id, "new_id": new_id},
    )

    await session.execute(
        text(
            """
            DELETE FROM bot_messages AS src
            WHERE src.chat_id = :old_id
              AND EXISTS (
                SELECT 1 FROM bot_messages AS dest
                WHERE dest.chat_id = :new_id AND dest.message_id = src.message_id
                  AND dest.created_at >= src.created_at
              )
            """
        ),
        {"old_id": old_id, "new_id": new_id},
    )
    await session.execute(
        text(
            """
            DELETE FROM bot_messages AS dest
            WHERE dest.chat_id = :new_id
              AND EXISTS (
                SELECT 1 FROM bot_messages AS src
                WHERE src.chat_id = :old_id AND src.message_id = dest.message_id
                  AND src.created_at > dest.created_at
              )
            """
        ),
        {"old_id": old_id, "new_id": new_id},
    )
    await session.execute(
        text("UPDATE bot_messages SET chat_id = :new_id WHERE chat_id = :old_id"),
        {"old_id": old_id, "new_id": new_id},
    )

    await session.execute(
        text(
            """
            DELETE FROM facts AS older
            WHERE older.origin_chat_id IN (:old_id, :new_id)
              AND EXISTS (
                SELECT 1 FROM facts AS newer
                WHERE newer.user_id = older.user_id
                  AND newer.key = older.key
                  AND newer.origin_chat_id IN (:old_id, :new_id)
                  AND newer.id <> older.id
                  AND (
                    newer.updated_at > older.updated_at
                    OR (newer.updated_at = older.updated_at AND newer.id > older.id)
                  )
                  AND (
                    (older.origin_chat_id = :old_id AND newer.origin_chat_id = :new_id)
                    OR (older.origin_chat_id = :new_id AND newer.origin_chat_id = :old_id)
                  )
              )
            """
        ),
        {"old_id": old_id, "new_id": new_id},
    )
    await session.execute(
        text("UPDATE facts SET origin_chat_id = :new_id WHERE origin_chat_id = :old_id"),
        {"old_id": old_id, "new_id": new_id},
    )

    for statement in (
        "UPDATE messages SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE summaries SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE pending_actions SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE watch_tasks SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE watch_tasks SET origin_chat_id = :new_id WHERE origin_chat_id = :old_id",
        "UPDATE work_items SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE reports SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE warns SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE feedback SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE ops_events SET chat_id = :new_id WHERE chat_id = :old_id",
        "UPDATE gap_signals SET chat_id = :new_id WHERE chat_id = :old_id",
    ):
        await session.execute(text(statement), {"old_id": old_id, "new_id": new_id})

    await session.execute(
        text(
            """
            DELETE FROM deletable_messages AS src
            WHERE src.chat_id = :old_id
              AND EXISTS (
                SELECT 1 FROM deletable_messages AS dest
                WHERE dest.chat_id = :new_id AND dest.message_id = src.message_id
              )
            """
        ),
        {"old_id": old_id, "new_id": new_id},
    )
    await session.execute(
        text("UPDATE deletable_messages SET chat_id = :new_id WHERE chat_id = :old_id"),
        {"old_id": old_id, "new_id": new_id},
    )

    if new is not None:
        await session.execute(text("DELETE FROM chats WHERE chat_id = :old_id"), {"old_id": old_id})
    else:
        await session.execute(
            text("UPDATE chats SET chat_type = 'supergroup', updated_at = now() WHERE chat_id = :new_id"),
            {"new_id": new_id},
        )
