from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.memory import Summary
from yuko.repositories._session import SessionOwner, embedding_list


class SummaryRepository(Protocol):
    async def add(
        self,
        *,
        chat_id: int,
        thread_id: int,
        kind: str,
        summary: str,
        user_id: int | None = None,
        from_message_id: int | None = None,
        to_message_id: int | None = None,
        embedding: list[float] | None = None,
    ) -> Summary: ...

    async def list_for_chat(self, chat_id: int, thread_id: int, *, limit: int = 20) -> list[Summary]: ...

    async def list_for_user(self, chat_id: int, user_id: int, *, limit: int = 20) -> list[Summary]: ...

    async def delete_for_user(self, user_id: int) -> int: ...

    async def delete_chat_summaries(self, chat_ids: list[int]) -> int: ...

    async def latest_chat_to_id(self, chat_id: int, thread_id: int) -> int: ...

    async def latest_open_chat(self, chat_id: int, thread_id: int) -> Summary | None: ...

    async def replace(
        self,
        summary_id: int,
        *,
        summary: str,
        kind: str | None = None,
        from_message_id: int | None = None,
        to_message_id: int | None = None,
        embedding: list[float] | None = None,
    ) -> Summary | None: ...

    async def delete_open_chat(self, chat_id: int, thread_id: int) -> int: ...

    async def ranges_for_topic(self, chat_id: int, thread_id: int) -> list[tuple[int, int]]: ...

    async def delete_older_than(self, *, days: int) -> int: ...


def _summary(row: object) -> Summary:
    data = row._mapping  # type: ignore[attr-defined]
    return Summary(
        id=data["id"],
        chat_id=data["chat_id"],
        thread_id=data["thread_id"],
        user_id=data["user_id"],
        kind=data["kind"],
        from_message_id=data["from_message_id"],
        to_message_id=data["to_message_id"],
        summary=data["summary"],
        embedding=embedding_list(data["embedding"]),
        created_at=data["created_at"],
    )


class PostgresSummaryRepository(SessionOwner):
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
        kind: str,
        summary: str,
        user_id: int | None = None,
        from_message_id: int | None = None,
        to_message_id: int | None = None,
        embedding: list[float] | None = None,
    ) -> Summary:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO summaries (
                            chat_id, thread_id, user_id, kind, from_message_id,
                            to_message_id, summary, embedding, created_at
                        ) VALUES (
                            :chat_id, :thread_id, :user_id, :kind, :from_message_id,
                            :to_message_id, :summary, :embedding, now()
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "thread_id": thread_id,
                        "user_id": user_id,
                        "kind": kind,
                        "from_message_id": from_message_id,
                        "to_message_id": to_message_id,
                        "summary": summary,
                        "embedding": embedding,
                    },
                )
            ).one()
            return _summary(row)

    async def list_for_chat(self, chat_id: int, thread_id: int, *, limit: int = 20) -> list[Summary]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM summaries
                        WHERE chat_id = :chat_id AND thread_id = :thread_id
                        ORDER BY created_at DESC, id DESC
                        LIMIT :limit
                        """
                    ),
                    {"chat_id": chat_id, "thread_id": thread_id, "limit": limit},
                )
            ).all()
            return [_summary(row) for row in rows]

    async def list_for_user(self, chat_id: int, user_id: int, *, limit: int = 20) -> list[Summary]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM summaries
                        WHERE chat_id = :chat_id AND user_id = :user_id
                        ORDER BY created_at DESC, id DESC
                        LIMIT :limit
                        """
                    ),
                    {"chat_id": chat_id, "user_id": user_id, "limit": limit},
                )
            ).all()
            return [_summary(row) for row in rows]

    async def delete_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM summaries WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)

    async def delete_chat_summaries(self, chat_ids: list[int]) -> int:
        if not chat_ids:
            return 0
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM summaries
                    WHERE kind IN ('chat', 'chat_open') AND chat_id = ANY(:chat_ids)
                    """
                ),
                {"chat_ids": chat_ids},
            )
            return int(result.rowcount or 0)

    async def latest_chat_to_id(self, chat_id: int, thread_id: int) -> int:
        async with self.session_scope() as session:
            value = await session.scalar(
                text(
                    """
                    SELECT COALESCE(MAX(to_message_id), 0) FROM summaries
                    WHERE chat_id = :chat_id AND thread_id = :thread_id AND kind = 'chat'
                    """
                ),
                {"chat_id": chat_id, "thread_id": thread_id},
            )
            return int(value or 0)

    async def latest_open_chat(self, chat_id: int, thread_id: int) -> Summary | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM summaries
                        WHERE chat_id = :chat_id AND thread_id = :thread_id AND kind = 'chat_open'
                        ORDER BY created_at DESC, id DESC
                        LIMIT 1
                        """
                    ),
                    {"chat_id": chat_id, "thread_id": thread_id},
                )
            ).first()
            return _summary(row) if row else None

    async def replace(
        self,
        summary_id: int,
        *,
        summary: str,
        kind: str | None = None,
        from_message_id: int | None = None,
        to_message_id: int | None = None,
        embedding: list[float] | None = None,
    ) -> Summary | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE summaries SET
                            summary = :summary,
                            kind = COALESCE(:kind, kind),
                            from_message_id = COALESCE(:from_message_id, from_message_id),
                            to_message_id = COALESCE(:to_message_id, to_message_id),
                            embedding = :embedding,
                            created_at = now()
                        WHERE id = :summary_id
                        RETURNING *
                        """
                    ),
                    {
                        "summary_id": summary_id,
                        "summary": summary,
                        "kind": kind,
                        "from_message_id": from_message_id,
                        "to_message_id": to_message_id,
                        "embedding": embedding,
                    },
                )
            ).first()
            return _summary(row) if row else None

    async def delete_open_chat(self, chat_id: int, thread_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM summaries
                    WHERE chat_id = :chat_id AND thread_id = :thread_id AND kind = 'chat_open'
                    """
                ),
                {"chat_id": chat_id, "thread_id": thread_id},
            )
            return int(result.rowcount or 0)

    async def ranges_for_topic(self, chat_id: int, thread_id: int) -> list[tuple[int, int]]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT from_message_id, to_message_id FROM summaries
                        WHERE chat_id = :chat_id AND thread_id = :thread_id
                          AND kind IN ('chat', 'chat_open')
                          AND from_message_id IS NOT NULL AND to_message_id IS NOT NULL
                        """
                    ),
                    {"chat_id": chat_id, "thread_id": thread_id},
                )
            ).all()
            return [(int(row[0]), int(row[1])) for row in rows]

    async def delete_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM summaries
                    WHERE created_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": days},
            )
            return int(result.rowcount or 0)
