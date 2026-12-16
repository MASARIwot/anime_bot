from __future__ import annotations

import zlib
from datetime import timedelta
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.ops import Feedback, MediaFile, OpsEvent
from yuko.repositories._session import SessionOwner


def _advisory_lock_key(kind: str, chat_id: int | None) -> int:
    """Stable positive int32 key for pg_advisory_xact_lock (not Python's salted hash)."""
    raw = f"{kind}:{'' if chat_id is None else chat_id}".encode()
    return zlib.crc32(raw) & 0x7FFFFFFF


class OpsRepository(Protocol):
    async def add_feedback(self, *, user_id: int, chat_id: int, body: str) -> Feedback: ...

    async def add_event(self, *, kind: str, chat_id: int | None = None, detail: str | None = None) -> OpsEvent: ...

    async def has_recent_event(
        self, kind: str, chat_id: int | None, *, within: timedelta = timedelta(minutes=10)
    ) -> bool: ...

    async def claim_event(
        self,
        *,
        kind: str,
        chat_id: int | None,
        detail: str | None,
        within: timedelta = timedelta(minutes=10),
    ) -> bool: ...

    async def get_media(self, content_key: str) -> MediaFile | None: ...

    async def put_media(self, content_key: str, file_id: str) -> MediaFile: ...

    async def delete_feedback_for_user(self, user_id: int) -> int: ...


def _feedback(row: object) -> Feedback:
    data = row._mapping  # type: ignore[attr-defined]
    return Feedback(
        id=data["id"],
        user_id=data["user_id"],
        chat_id=data["chat_id"],
        body=data["body"],
        created_at=data["created_at"],
    )


def _event(row: object) -> OpsEvent:
    data = row._mapping  # type: ignore[attr-defined]
    return OpsEvent(
        id=data["id"],
        kind=data["kind"],
        chat_id=data["chat_id"],
        detail=data["detail"],
        created_at=data["created_at"],
    )


def _media(row: object) -> MediaFile:
    data = row._mapping  # type: ignore[attr-defined]
    return MediaFile(content_key=data["content_key"], file_id=data["file_id"], created_at=data["created_at"])


class PostgresOpsRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def add_feedback(self, *, user_id: int, chat_id: int, body: str) -> Feedback:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO feedback (user_id, chat_id, body, created_at)
                        VALUES (:user_id, :chat_id, :body, now())
                        RETURNING *
                        """
                    ),
                    {"user_id": user_id, "chat_id": chat_id, "body": body},
                )
            ).one()
            return _feedback(row)

    async def delete_feedback_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM feedback WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)

    async def add_event(self, *, kind: str, chat_id: int | None = None, detail: str | None = None) -> OpsEvent:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO ops_events (kind, chat_id, detail, created_at)
                        VALUES (:kind, :chat_id, :detail, now())
                        RETURNING *
                        """
                    ),
                    {"kind": kind, "chat_id": chat_id, "detail": detail},
                )
            ).one()
            return _event(row)

    async def has_recent_event(
        self, kind: str, chat_id: int | None, *, within: timedelta = timedelta(minutes=10)
    ) -> bool:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        SELECT 1 FROM ops_events
                        WHERE kind = :kind
                          AND chat_id IS NOT DISTINCT FROM :chat_id
                          AND created_at >= now() - CAST(:seconds AS integer) * interval '1 second'
                        LIMIT 1
                        """
                    ),
                    {"kind": kind, "chat_id": chat_id, "seconds": int(within.total_seconds())},
                )
            ).first()
            return row is not None

    async def claim_event(
        self,
        *,
        kind: str,
        chat_id: int | None,
        detail: str | None,
        within: timedelta = timedelta(minutes=10),
    ) -> bool:
        """Insert an ops event unless the same kind+chat was recorded inside ``within``.

        Uses a transaction-scoped advisory lock so concurrent handlers cannot
        double-claim the same alarm/maintenance notice.
        """
        lock_key = _advisory_lock_key(kind, chat_id)
        async with self.session_scope() as session:
            await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})
            recent = (
                await session.execute(
                    text(
                        """
                        SELECT 1 FROM ops_events
                        WHERE kind = :kind
                          AND chat_id IS NOT DISTINCT FROM :chat_id
                          AND created_at >= now() - CAST(:seconds AS integer) * interval '1 second'
                        LIMIT 1
                        """
                    ),
                    {"kind": kind, "chat_id": chat_id, "seconds": int(within.total_seconds())},
                )
            ).first()
            if recent is not None:
                return False
            await session.execute(
                text(
                    """
                    INSERT INTO ops_events (kind, chat_id, detail, created_at)
                    VALUES (:kind, :chat_id, :detail, now())
                    """
                ),
                {"kind": kind, "chat_id": chat_id, "detail": detail},
            )
            return True

    async def get_media(self, content_key: str) -> MediaFile | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text("SELECT * FROM media_files WHERE content_key = :content_key"),
                    {"content_key": content_key},
                )
            ).first()
            return _media(row) if row else None

    async def put_media(self, content_key: str, file_id: str) -> MediaFile:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO media_files (content_key, file_id, created_at)
                        VALUES (:content_key, :file_id, now())
                        ON CONFLICT (content_key) DO UPDATE SET file_id = EXCLUDED.file_id
                        RETURNING *
                        """
                    ),
                    {"content_key": content_key, "file_id": file_id},
                )
            ).one()
            return _media(row)
