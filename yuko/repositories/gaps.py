"""Postgres store for repeated product-gap signals."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.gap import GapKind, GapSignal
from yuko.repositories._session import SessionOwner


class GapRepository(Protocol):
    async def add_signal(self, *, kind: GapKind, user_id: int, chat_id: int) -> GapSignal: ...

    async def count_open(self, kind: GapKind, *, within: timedelta) -> int: ...

    async def last_posted_at(self, kind: GapKind) -> datetime | None: ...

    async def mark_posted(self, kind: GapKind, *, within: timedelta) -> int: ...

    async def delete_for_user(self, user_id: int) -> int: ...

    async def delete_older_than(self, *, days: int) -> int: ...


def _signal(row: object) -> GapSignal:
    data = row._mapping  # type: ignore[attr-defined]
    return GapSignal(
        id=data["id"],
        kind=GapKind(data["kind"]),
        user_id=data["user_id"],
        chat_id=data["chat_id"],
        created_at=data["created_at"],
        posted_at=data["posted_at"],
    )


class PostgresGapRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def add_signal(self, *, kind: GapKind, user_id: int, chat_id: int) -> GapSignal:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO gap_signals (kind, user_id, chat_id, created_at)
                        VALUES (:kind, :user_id, :chat_id, now())
                        RETURNING *
                        """
                    ),
                    {"kind": kind.value, "user_id": user_id, "chat_id": chat_id},
                )
            ).one()
            return _signal(row)

    async def count_open(self, kind: GapKind, *, within: timedelta) -> int:
        """Unposted signals in the window, skipping users who opted out."""
        async with self.session_scope() as session:
            value = await session.scalar(
                text(
                    """
                    SELECT COUNT(*) FROM gap_signals AS s
                    WHERE s.kind = :kind
                      AND s.posted_at IS NULL
                      AND s.created_at >= now() - CAST(:seconds AS integer) * interval '1 second'
                      AND NOT EXISTS (
                        SELECT 1 FROM users AS u
                        WHERE u.user_id = s.user_id AND u.opted_out = true
                      )
                    """
                ),
                {"kind": kind.value, "seconds": int(within.total_seconds())},
            )
            return int(value or 0)

    async def last_posted_at(self, kind: GapKind) -> datetime | None:
        async with self.session_scope() as session:
            value = await session.scalar(
                text("SELECT MAX(posted_at) FROM gap_signals WHERE kind = :kind"),
                {"kind": kind.value},
            )
            return value

    async def mark_posted(self, kind: GapKind, *, within: timedelta) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    UPDATE gap_signals
                    SET posted_at = now()
                    WHERE kind = :kind
                      AND posted_at IS NULL
                      AND created_at >= now() - CAST(:seconds AS integer) * interval '1 second'
                    """
                ),
                {"kind": kind.value, "seconds": int(within.total_seconds())},
            )
            return int(result.rowcount or 0)

    async def delete_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM gap_signals WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)

    async def delete_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM gap_signals
                    WHERE created_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": days},
            )
            return int(result.rowcount or 0)
