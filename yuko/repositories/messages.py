from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.memory import BotMessage, Message
from yuko.repositories._session import SessionOwner, embedding_list


class MessageRepository(Protocol):
    async def add(
        self,
        *,
        chat_id: int,
        thread_id: int,
        user_id: int,
        role: str,
        content: str,
        telegram_message_id: int | None = None,
        embedding: list[float] | None = None,
    ) -> Message: ...

    async def recent_in_thread(self, chat_id: int, thread_id: int, limit: int = 30) -> list[Message]: ...

    async def recent_for_user(self, chat_id: int, user_id: int, limit: int = 20) -> list[Message]: ...

    async def recent_embedded(self, chat_id: int, user_id: int, limit: int = 400) -> list[Message]: ...

    async def set_embedding(self, message_id: int, embedding: list[float] | None) -> Message | None: ...

    async def add_bot_message(
        self,
        *,
        chat_id: int,
        message_id: int,
        user_id: int,
        snippet: str,
        full_text: bool = False,
    ) -> BotMessage: ...

    async def get_bot_message(self, chat_id: int, message_id: int) -> BotMessage | None: ...

    async def chat_ids_for_user(self, user_id: int) -> list[int]: ...

    async def delete_for_user(self, user_id: int) -> int: ...

    async def delete_bot_messages_for_user(self, user_id: int) -> int: ...

    async def topics_with_messages(self) -> list[tuple[int, int]]: ...

    async def messages_after(
        self, chat_id: int, thread_id: int, after_id: int
    ) -> list[Message]: ...

    async def older_than(self, *, days: int) -> list[Message]: ...

    async def delete_ids(self, message_ids: list[int]) -> int: ...

    async def delete_bot_messages_older_than(self, *, days: int) -> int: ...


def _message(row: object) -> Message:
    data = row._mapping  # type: ignore[attr-defined]
    return Message(
        id=data["id"],
        chat_id=data["chat_id"],
        thread_id=data["thread_id"],
        user_id=data["user_id"],
        role=data["role"],
        content=data["content"],
        telegram_message_id=data["telegram_message_id"],
        embedding=embedding_list(data["embedding"]),
        created_at=data["created_at"],
    )


def _bot_message(row: object) -> BotMessage:
    data = row._mapping  # type: ignore[attr-defined]
    return BotMessage(
        chat_id=data["chat_id"],
        message_id=data["message_id"],
        user_id=data["user_id"],
        snippet=data["snippet"],
        created_at=data["created_at"],
        full_text=bool(data["full_text"]),
    )


class PostgresMessageRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def add(
        self,
        *,
        chat_id: int,
        thread_id: int,
        user_id: int,
        role: str,
        content: str,
        telegram_message_id: int | None = None,
        embedding: list[float] | None = None,
    ) -> Message:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO messages (
                            chat_id, thread_id, user_id, role, content,
                            telegram_message_id, embedding, created_at
                        ) VALUES (
                            :chat_id, :thread_id, :user_id, :role, :content,
                            :telegram_message_id, :embedding, now()
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "thread_id": thread_id,
                        "user_id": user_id,
                        "role": role,
                        "content": content,
                        "telegram_message_id": telegram_message_id,
                        "embedding": embedding,
                    },
                )
            ).one()
            return _message(row)

    async def recent_in_thread(self, chat_id: int, thread_id: int, limit: int = 30) -> list[Message]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM messages
                        WHERE chat_id = :chat_id AND thread_id = :thread_id
                        ORDER BY created_at DESC, id DESC
                        LIMIT :limit
                        """
                    ),
                    {"chat_id": chat_id, "thread_id": thread_id, "limit": limit},
                )
            ).all()
            return [_message(row) for row in rows]

    async def recent_for_user(self, chat_id: int, user_id: int, limit: int = 20) -> list[Message]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM messages
                        WHERE chat_id = :chat_id AND user_id = :user_id
                        ORDER BY created_at DESC, id DESC
                        LIMIT :limit
                        """
                    ),
                    {"chat_id": chat_id, "user_id": user_id, "limit": limit},
                )
            ).all()
            return [_message(row) for row in rows]

    async def recent_embedded(self, chat_id: int, user_id: int, limit: int = 400) -> list[Message]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM messages
                        WHERE chat_id = :chat_id AND user_id = :user_id AND embedding IS NOT NULL
                        ORDER BY created_at DESC, id DESC
                        LIMIT :limit
                        """
                    ),
                    {"chat_id": chat_id, "user_id": user_id, "limit": limit},
                )
            ).all()
            return [_message(row) for row in rows]

    async def set_embedding(self, message_id: int, embedding: list[float] | None) -> Message | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        "UPDATE messages SET embedding = :embedding WHERE id = :id RETURNING *"
                    ),
                    {"id": message_id, "embedding": embedding},
                )
            ).first()
            return _message(row) if row else None

    async def add_bot_message(
        self,
        *,
        chat_id: int,
        message_id: int,
        user_id: int,
        snippet: str,
        full_text: bool = False,
    ) -> BotMessage:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO bot_messages (chat_id, message_id, user_id, snippet, full_text, created_at)
                        VALUES (:chat_id, :message_id, :user_id, :snippet, :full_text, now())
                        ON CONFLICT (chat_id, message_id) DO UPDATE SET
                            user_id = EXCLUDED.user_id,
                            snippet = EXCLUDED.snippet,
                            full_text = EXCLUDED.full_text,
                            created_at = now()
                        RETURNING *
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "user_id": user_id,
                        "snippet": snippet,
                        "full_text": full_text,
                    },
                )
            ).one()
            return _bot_message(row)

    async def get_bot_message(self, chat_id: int, message_id: int) -> BotMessage | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT * FROM bot_messages WHERE chat_id = :chat_id AND message_id = :message_id"
                    ),
                    {"chat_id": chat_id, "message_id": message_id},
                )
            ).first()
            return _bot_message(row) if row else None

    async def chat_ids_for_user(self, user_id: int) -> list[int]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT DISTINCT chat_id FROM messages WHERE user_id = :user_id"),
                    {"user_id": user_id},
                )
            ).all()
            return [int(row[0]) for row in rows]

    async def delete_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM messages WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)

    async def delete_bot_messages_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM bot_messages WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)

    async def topics_with_messages(self) -> list[tuple[int, int]]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT DISTINCT chat_id, thread_id FROM messages ORDER BY chat_id, thread_id")
                )
            ).all()
            return [(int(row[0]), int(row[1])) for row in rows]

    async def messages_after(self, chat_id: int, thread_id: int, after_id: int) -> list[Message]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM messages
                        WHERE chat_id = :chat_id AND thread_id = :thread_id AND id > :after_id
                        ORDER BY id ASC
                        """
                    ),
                    {"chat_id": chat_id, "thread_id": thread_id, "after_id": after_id},
                )
            ).all()
            return [_message(row) for row in rows]

    async def older_than(self, *, days: int) -> list[Message]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM messages
                        WHERE created_at < now() - CAST(:days AS integer) * interval '1 day'
                        ORDER BY chat_id, thread_id, id
                        """
                    ),
                    {"days": days},
                )
            ).all()
            return [_message(row) for row in rows]

    async def delete_ids(self, message_ids: list[int]) -> int:
        if not message_ids:
            return 0
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM messages WHERE id = ANY(:ids)"),
                {"ids": message_ids},
            )
            return int(result.rowcount or 0)

    async def delete_bot_messages_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM bot_messages
                    WHERE created_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": days},
            )
            return int(result.rowcount or 0)
