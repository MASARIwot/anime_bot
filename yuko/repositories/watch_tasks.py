from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.watch import WatchRun, WatchTask
from yuko.repositories._session import SessionOwner


class WatchTaskRepository(Protocol):
    async def create(
        self,
        *,
        owner_user_id: int,
        chat_id: int,
        origin_chat_id: int,
        origin: str,
        visibility: str,
        raw_request: str,
        status: str = "draft",
        thread_id: int = 0,
        subject: str | None = None,
        subject_kind: str | None = None,
        query: str | None = None,
        candidates: list[Any] | None = None,
        cadence: str | None = None,
        timezone: str = "Europe/Kyiv",
        local_hour: int = 10,
        next_run_at: datetime | None = None,
    ) -> WatchTask: ...

    async def get(self, task_id: int) -> WatchTask | None: ...

    async def list_for_owner(self, owner_user_id: int) -> list[WatchTask]: ...

    async def save(self, task: WatchTask) -> WatchTask: ...

    async def claim_due(self, limit: int = 5) -> list[WatchTask]: ...

    async def add_run(
        self,
        *,
        task_id: int,
        status: str,
        result_summary: str | None = None,
        result_hash: str | None = None,
        error: str | None = None,
        delivered_message_id: int | None = None,
        finished_at: datetime | None = None,
    ) -> WatchRun: ...

    async def list_runs(self, task_id: int) -> list[WatchRun]: ...

    async def delivered_for_owner(self, owner_user_id: int) -> list[tuple[int, int]]: ...

    async def delete_for_owner(self, owner_user_id: int) -> int: ...

    async def extend_lease(self, task_id: int) -> None: ...

    async def latest_summary(self, task_id: int) -> str | None: ...


def _task(row: object) -> WatchTask:
    data = row._mapping  # type: ignore[attr-defined]
    candidates = data["candidates"]
    if isinstance(candidates, str):
        candidates = json.loads(candidates)
    return WatchTask(
        id=data["id"],
        owner_user_id=data["owner_user_id"],
        chat_id=data["chat_id"],
        origin_chat_id=data["origin_chat_id"],
        thread_id=data["thread_id"],
        origin=data["origin"],
        visibility=data["visibility"],
        status=data["status"],
        raw_request=data["raw_request"],
        subject=data["subject"],
        subject_kind=data["subject_kind"],
        query=data["query"],
        candidates=list(candidates) if candidates is not None else None,
        cadence=data["cadence"],
        timezone=data["timezone"],
        local_hour=data["local_hour"],
        next_run_at=data["next_run_at"],
        last_run_at=data["last_run_at"],
        last_result_hash=data["last_result_hash"],
        failure_count=data["failure_count"],
        last_error=data["last_error"],
        locked_until=data["locked_until"],
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


def _run(row: object) -> WatchRun:
    data = row._mapping  # type: ignore[attr-defined]
    return WatchRun(
        id=data["id"],
        task_id=data["task_id"],
        started_at=data["started_at"],
        finished_at=data["finished_at"],
        status=data["status"],
        result_summary=data["result_summary"],
        result_hash=data["result_hash"],
        error=data["error"],
        delivered_message_id=data["delivered_message_id"],
    )


class PostgresWatchTaskRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def create(
        self,
        *,
        owner_user_id: int,
        chat_id: int,
        origin_chat_id: int,
        origin: str,
        visibility: str,
        raw_request: str,
        status: str = "draft",
        thread_id: int = 0,
        subject: str | None = None,
        subject_kind: str | None = None,
        query: str | None = None,
        candidates: list[Any] | None = None,
        cadence: str | None = None,
        timezone: str = "Europe/Kyiv",
        local_hour: int = 10,
        next_run_at: datetime | None = None,
    ) -> WatchTask:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO watch_tasks (
                            owner_user_id, chat_id, origin_chat_id, thread_id, origin, visibility,
                            status, raw_request, subject, subject_kind, query, candidates, cadence,
                            timezone, local_hour, next_run_at, created_at, updated_at
                        ) VALUES (
                            :owner_user_id, :chat_id, :origin_chat_id, :thread_id, :origin, :visibility,
                            :status, :raw_request, :subject, :subject_kind, :query,
                            CAST(:candidates AS jsonb), :cadence,
                            :timezone, :local_hour, :next_run_at, now(), now()
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "owner_user_id": owner_user_id,
                        "chat_id": chat_id,
                        "origin_chat_id": origin_chat_id,
                        "thread_id": thread_id,
                        "origin": origin,
                        "visibility": visibility,
                        "status": status,
                        "raw_request": raw_request,
                        "subject": subject,
                        "subject_kind": subject_kind,
                        "query": query,
                        "candidates": json.dumps(candidates) if candidates is not None else None,
                        "cadence": cadence,
                        "timezone": timezone,
                        "local_hour": local_hour,
                        "next_run_at": next_run_at,
                    },
                )
            ).one()
            return _task(row)

    async def get(self, task_id: int) -> WatchTask | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(text("SELECT * FROM watch_tasks WHERE id = :id"), {"id": task_id})
            ).first()
            return _task(row) if row else None

    async def list_for_owner(self, owner_user_id: int) -> list[WatchTask]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT * FROM watch_tasks WHERE owner_user_id = :owner ORDER BY created_at DESC"
                    ),
                    {"owner": owner_user_id},
                )
            ).all()
            return [_task(row) for row in rows]

    async def save(self, task: WatchTask) -> WatchTask:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE watch_tasks SET
                            chat_id = :chat_id,
                            origin_chat_id = :origin_chat_id,
                            thread_id = :thread_id,
                            origin = :origin,
                            visibility = :visibility,
                            status = :status,
                            raw_request = :raw_request,
                            subject = :subject,
                            subject_kind = :subject_kind,
                            query = :query,
                            candidates = CAST(:candidates AS jsonb),
                            cadence = :cadence,
                            timezone = :timezone,
                            local_hour = :local_hour,
                            next_run_at = :next_run_at,
                            last_run_at = :last_run_at,
                            last_result_hash = :last_result_hash,
                            failure_count = :failure_count,
                            last_error = :last_error,
                            locked_until = :locked_until,
                            updated_at = now()
                        WHERE id = :id
                        RETURNING *
                        """
                    ),
                    {
                        "id": task.id,
                        "chat_id": task.chat_id,
                        "origin_chat_id": task.origin_chat_id,
                        "thread_id": task.thread_id,
                        "origin": task.origin,
                        "visibility": task.visibility,
                        "status": task.status,
                        "raw_request": task.raw_request,
                        "subject": task.subject,
                        "subject_kind": task.subject_kind,
                        "query": task.query,
                        "candidates": json.dumps(task.candidates) if task.candidates is not None else None,
                        "cadence": task.cadence,
                        "timezone": task.timezone,
                        "local_hour": task.local_hour,
                        "next_run_at": task.next_run_at,
                        "last_run_at": task.last_run_at,
                        "last_result_hash": task.last_result_hash,
                        "failure_count": task.failure_count,
                        "last_error": task.last_error,
                        "locked_until": task.locked_until,
                    },
                )
            ).one()
            return _task(row)

    async def claim_due(self, limit: int = 5) -> list[WatchTask]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        UPDATE watch_tasks
                        SET locked_until = now() + interval '10 minutes'
                        WHERE id IN (
                            SELECT id FROM watch_tasks
                            WHERE status = 'active'
                              AND next_run_at <= now()
                              AND (locked_until IS NULL OR locked_until < now())
                            ORDER BY next_run_at
                            LIMIT :limit
                            FOR UPDATE SKIP LOCKED
                        )
                        RETURNING *
                        """
                    ),
                    {"limit": limit},
                )
            ).all()
            return [_task(row) for row in rows]

    async def add_run(
        self,
        *,
        task_id: int,
        status: str,
        result_summary: str | None = None,
        result_hash: str | None = None,
        error: str | None = None,
        delivered_message_id: int | None = None,
        finished_at: datetime | None = None,
    ) -> WatchRun:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO watch_runs (
                            task_id, started_at, finished_at, status, result_summary,
                            result_hash, error, delivered_message_id
                        ) VALUES (
                            :task_id, now(), COALESCE(:finished_at, now()), :status, :result_summary,
                            :result_hash, :error, :delivered_message_id
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "task_id": task_id,
                        "finished_at": finished_at,
                        "status": status,
                        "result_summary": result_summary,
                        "result_hash": result_hash,
                        "error": error,
                        "delivered_message_id": delivered_message_id,
                    },
                )
            ).one()
            return _run(row)

    async def list_runs(self, task_id: int) -> list[WatchRun]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT * FROM watch_runs WHERE task_id = :task_id ORDER BY started_at"),
                    {"task_id": task_id},
                )
            ).all()
            return [_run(row) for row in rows]

    async def delivered_for_owner(self, owner_user_id: int) -> list[tuple[int, int]]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT t.chat_id, r.delivered_message_id
                        FROM watch_runs AS r
                        JOIN watch_tasks AS t ON t.id = r.task_id
                        WHERE t.owner_user_id = :owner
                          AND r.delivered_message_id IS NOT NULL
                        """
                    ),
                    {"owner": owner_user_id},
                )
            ).all()
            return [(int(row[0]), int(row[1])) for row in rows]

    async def delete_for_owner(self, owner_user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM watch_tasks WHERE owner_user_id = :owner"),
                {"owner": owner_user_id},
            )
            return int(result.rowcount or 0)

    async def extend_lease(self, task_id: int) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    UPDATE watch_tasks
                    SET locked_until = now() + interval '10 minutes', updated_at = now()
                    WHERE id = :id
                    """
                ),
                {"id": task_id},
            )

    async def latest_summary(self, task_id: int) -> str | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        SELECT result_summary FROM watch_runs
                        WHERE task_id = :task_id AND result_summary IS NOT NULL
                        ORDER BY started_at DESC
                        LIMIT 1
                        """
                    ),
                    {"task_id": task_id},
                )
            ).first()
            return str(row[0]) if row and row[0] is not None else None
