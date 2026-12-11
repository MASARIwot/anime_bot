from __future__ import annotations

import json
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.db.blocklist_seed import DEFAULT_BLOCKLIST
from yuko.domain.moderation import BlocklistKeyword, ModerationAction, Report, Warn
from yuko.repositories._session import SessionOwner


class ModerationRepository(Protocol):
    async def list_keywords(self) -> list[BlocklistKeyword]: ...

    async def add_keyword(self, keyword: str, added_by: int | None = None) -> BlocklistKeyword: ...

    async def seed_defaults_if_empty(self) -> int: ...

    async def create_report(self, **fields: Any) -> Report: ...

    async def get_report(self, report_id: int) -> Report | None: ...

    async def set_report_status(
        self, report_id: int, status: str, *, resolved_by: int | None = None
    ) -> Report | None: ...

    async def add_warn(
        self,
        *,
        chat_id: int,
        user_id: int,
        username: str | None = None,
        reason: str | None = None,
        report_id: int | None = None,
        created_by: int | None = None,
    ) -> Warn: ...

    async def count_warns(self, chat_id: int, user_id: int) -> int: ...

    async def add_action(
        self, *, report_id: int, action: str, actor_user_id: int, detail: str | None = None
    ) -> ModerationAction: ...

    async def blank_excerpts_for_user(self, user_id: int) -> int: ...

    async def clear_warn_usernames(self, user_id: int) -> int: ...

    async def staff_copies_for_user(self, user_id: int) -> list[tuple[int, int]]: ...

    async def set_staff_message(
        self, report_id: int, moderation_chat_id: int, moderation_message_id: int
    ) -> None: ...

    async def close_if_open(
        self, report_id: int, status: str, *, resolved_by: int | None = None
    ) -> Report | None: ...

    async def set_analysis(self, report_id: int, analysis: dict[str, Any] | None) -> None: ...


def _keyword(row: object) -> BlocklistKeyword:
    data = row._mapping  # type: ignore[attr-defined]
    return BlocklistKeyword(keyword=data["keyword"], added_by=data["added_by"], created_at=data["created_at"])


def _report(row: object) -> Report:
    data = row._mapping  # type: ignore[attr-defined]
    analysis = data["analysis"]
    if isinstance(analysis, str):
        analysis = json.loads(analysis)
    return Report(
        id=data["id"],
        chat_id=data["chat_id"],
        thread_id=data["thread_id"],
        reporter_user_id=data["reporter_user_id"],
        reported_user_id=data["reported_user_id"],
        reported_message_id=data["reported_message_id"],
        reason=data["reason"],
        reported_excerpt=data["reported_excerpt"],
        reported_opted_out=data["reported_opted_out"],
        analysis=dict(analysis) if analysis is not None else None,
        status=data["status"],
        moderation_chat_id=data["moderation_chat_id"],
        moderation_message_id=data["moderation_message_id"],
        created_at=data["created_at"],
        resolved_at=data["resolved_at"],
        resolved_by=data["resolved_by"],
    )


def _warn(row: object) -> Warn:
    data = row._mapping  # type: ignore[attr-defined]
    return Warn(
        id=data["id"],
        chat_id=data["chat_id"],
        user_id=data["user_id"],
        username=data["username"],
        reason=data["reason"],
        report_id=data["report_id"],
        created_by=data["created_by"],
        created_at=data["created_at"],
    )


def _action(row: object) -> ModerationAction:
    data = row._mapping  # type: ignore[attr-defined]
    return ModerationAction(
        id=data["id"],
        report_id=data["report_id"],
        action=data["action"],
        actor_user_id=data["actor_user_id"],
        detail=data["detail"],
        created_at=data["created_at"],
    )


class PostgresModerationRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def list_keywords(self) -> list[BlocklistKeyword]:
        async with self.session_scope() as session:
            rows = (await session.execute(text("SELECT * FROM blocklist_keywords ORDER BY keyword"))).all()
            return [_keyword(row) for row in rows]

    async def add_keyword(self, keyword: str, added_by: int | None = None) -> BlocklistKeyword:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO blocklist_keywords (keyword, added_by, created_at)
                        VALUES (:keyword, :added_by, now())
                        ON CONFLICT (keyword) DO UPDATE SET keyword = EXCLUDED.keyword
                        RETURNING *
                        """
                    ),
                    {"keyword": keyword.strip().lower(), "added_by": added_by},
                )
            ).one()
            return _keyword(row)

    async def seed_defaults_if_empty(self) -> int:
        async with self.session_scope() as session:
            count = await session.scalar(text("SELECT COUNT(*) FROM blocklist_keywords"))
            if count:
                return 0
            for keyword in DEFAULT_BLOCKLIST:
                await session.execute(
                    text(
                        "INSERT INTO blocklist_keywords (keyword, added_by, created_at) "
                        "VALUES (:keyword, NULL, now()) ON CONFLICT (keyword) DO NOTHING"
                    ),
                    {"keyword": keyword},
                )
            return len(DEFAULT_BLOCKLIST)

    async def create_report(
        self,
        *,
        chat_id: int,
        reporter_user_id: int,
        reported_user_id: int,
        thread_id: int = 0,
        reported_message_id: int | None = None,
        reason: str | None = None,
        reported_excerpt: str | None = None,
        reported_opted_out: bool = False,
        analysis: dict[str, Any] | None = None,
        status: str = "open",
        moderation_chat_id: int | None = None,
        moderation_message_id: int | None = None,
    ) -> Report:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO reports (
                            chat_id, thread_id, reporter_user_id, reported_user_id,
                            reported_message_id, reason, reported_excerpt, reported_opted_out,
                            analysis, status, moderation_chat_id, moderation_message_id, created_at
                        ) VALUES (
                            :chat_id, :thread_id, :reporter_user_id, :reported_user_id,
                            :reported_message_id, :reason, :reported_excerpt, :reported_opted_out,
                            CAST(:analysis AS jsonb), :status, :moderation_chat_id,
                            :moderation_message_id, now()
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "thread_id": thread_id,
                        "reporter_user_id": reporter_user_id,
                        "reported_user_id": reported_user_id,
                        "reported_message_id": reported_message_id,
                        "reason": reason,
                        "reported_excerpt": reported_excerpt,
                        "reported_opted_out": reported_opted_out,
                        "analysis": json.dumps(analysis) if analysis is not None else None,
                        "status": status,
                        "moderation_chat_id": moderation_chat_id,
                        "moderation_message_id": moderation_message_id,
                    },
                )
            ).one()
            return _report(row)

    async def get_report(self, report_id: int) -> Report | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(text("SELECT * FROM reports WHERE id = :id"), {"id": report_id})
            ).first()
            return _report(row) if row else None

    async def set_report_status(
        self, report_id: int, status: str, *, resolved_by: int | None = None
    ) -> Report | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE reports SET
                            status = :status,
                            resolved_at = now(),
                            resolved_by = :resolved_by
                        WHERE id = :id
                        RETURNING *
                        """
                    ),
                    {"id": report_id, "status": status, "resolved_by": resolved_by},
                )
            ).first()
            return _report(row) if row else None

    async def add_warn(
        self,
        *,
        chat_id: int,
        user_id: int,
        username: str | None = None,
        reason: str | None = None,
        report_id: int | None = None,
        created_by: int | None = None,
    ) -> Warn:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO warns (chat_id, user_id, username, reason, report_id, created_by, created_at)
                        VALUES (:chat_id, :user_id, :username, :reason, :report_id, :created_by, now())
                        RETURNING *
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "user_id": user_id,
                        "username": username,
                        "reason": reason,
                        "report_id": report_id,
                        "created_by": created_by,
                    },
                )
            ).one()
            return _warn(row)

    async def count_warns(self, chat_id: int, user_id: int) -> int:
        async with self.session_scope() as session:
            count = await session.scalar(
                text("SELECT COUNT(*) FROM warns WHERE chat_id = :chat_id AND user_id = :user_id"),
                {"chat_id": chat_id, "user_id": user_id},
            )
            return int(count or 0)

    async def add_action(
        self, *, report_id: int, action: str, actor_user_id: int, detail: str | None = None
    ) -> ModerationAction:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO moderation_actions (report_id, action, actor_user_id, detail, created_at)
                        VALUES (:report_id, :action, :actor_user_id, :detail, now())
                        RETURNING *
                        """
                    ),
                    {
                        "report_id": report_id,
                        "action": action,
                        "actor_user_id": actor_user_id,
                        "detail": detail,
                    },
                )
            ).one()
            return _action(row)

    async def blank_excerpts_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("UPDATE reports SET reported_excerpt = NULL WHERE reported_user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)

    async def clear_warn_usernames(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("UPDATE warns SET username = NULL WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)

    async def staff_copies_for_user(self, user_id: int) -> list[tuple[int, int]]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT moderation_chat_id, moderation_message_id
                        FROM reports
                        WHERE reported_user_id = :user_id
                          AND moderation_chat_id IS NOT NULL
                          AND moderation_message_id IS NOT NULL
                        """
                    ),
                    {"user_id": user_id},
                )
            ).all()
            return [(int(row[0]), int(row[1])) for row in rows]

    async def set_staff_message(
        self, report_id: int, moderation_chat_id: int, moderation_message_id: int
    ) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    UPDATE reports
                    SET moderation_chat_id = :chat_id, moderation_message_id = :message_id
                    WHERE id = :id
                    """
                ),
                {"id": report_id, "chat_id": moderation_chat_id, "message_id": moderation_message_id},
            )

    async def close_if_open(
        self, report_id: int, status: str, *, resolved_by: int | None = None
    ) -> Report | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE reports SET
                            status = :status,
                            resolved_at = now(),
                            resolved_by = :resolved_by
                        WHERE id = :id AND status = 'open'
                        RETURNING *
                        """
                    ),
                    {"id": report_id, "status": status, "resolved_by": resolved_by},
                )
            ).first()
            return _report(row) if row else None

    async def set_analysis(self, report_id: int, analysis: dict[str, Any] | None) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text("UPDATE reports SET analysis = CAST(:analysis AS jsonb) WHERE id = :id"),
                {
                    "id": report_id,
                    "analysis": json.dumps(analysis) if analysis is not None else None,
                },
            )
