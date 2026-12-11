"""Bot messages that privacy deletion may still remove from Telegram."""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.view import TelegramCopy
from yuko.repositories._session import SessionOwner


class DeletableMessageRepository(Protocol):
    async def record(self, *, chat_id: int, message_id: int, user_id: int, kind: str) -> None: ...

    async def list_for_user(self, user_id: int) -> list[TelegramCopy]: ...

    async def delete_for_user(self, user_id: int) -> int: ...


class PostgresDeletableMessageRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def record(self, *, chat_id: int, message_id: int, user_id: int, kind: str) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO deletable_messages (chat_id, message_id, user_id, kind, created_at)
                    VALUES (:chat_id, :message_id, :user_id, :kind, now())
                    ON CONFLICT (chat_id, message_id) DO UPDATE SET
                        user_id = EXCLUDED.user_id,
                        kind = EXCLUDED.kind,
                        created_at = now()
                    """
                ),
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "user_id": user_id,
                    "kind": kind,
                },
            )

    async def list_for_user(self, user_id: int) -> list[TelegramCopy]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT chat_id, message_id FROM deletable_messages
                        WHERE user_id = :user_id
                        ORDER BY created_at
                        """
                    ),
                    {"user_id": user_id},
                )
            ).all()
            return [TelegramCopy(chat_id=row[0], message_id=row[1]) for row in rows]

    async def delete_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM deletable_messages WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)
