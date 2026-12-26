from __future__ import annotations

from datetime import datetime
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.work import WorkItem
from yuko.repositories._session import SessionOwner


class WorkItemRepository(Protocol):
    async def create(
        self,
        *,
        chat_id: int,
        thread_id: int,
        created_by: int,
        visibility: str,
        title: str,
        status: str = "open",
        assignee_user_id: int | None = None,
        progress_note: str | None = None,
        blocker_note: str | None = None,
        depends_on_id: int | None = None,
        due_at: datetime | None = None,
        due_has_time: bool = False,
    ) -> WorkItem: ...

    async def get(self, item_id: int) -> WorkItem | None: ...

    async def list_in_thread(self, chat_id: int, thread_id: int) -> list[WorkItem]: ...

    async def save(self, item: WorkItem) -> WorkItem: ...

    async def take_if_open(self, item_id: int, assignee_user_id: int) -> WorkItem | None: ...

    async def close_if_open(self, item_id: int, closed_at: datetime) -> WorkItem | None: ...

    async def dependents_of(self, item_id: int) -> list[WorkItem]: ...

    async def list_pending_reminders(self) -> list[WorkItem]: ...

    async def claim_due_reminder(
        self,
        item_id: int,
        *,
        due_at: datetime | None,
        due_has_time: bool,
    ) -> WorkItem | None: ...

    async def release_due_reminder(self, item_id: int) -> None: ...

    async def delete_private_for_user(self, user_id: int) -> int: ...

    async def unassign_user(self, user_id: int) -> int: ...


def _item(row: object) -> WorkItem:
    data = row._mapping  # type: ignore[attr-defined]
    return WorkItem(
        id=data["id"],
        chat_id=data["chat_id"],
        thread_id=data["thread_id"],
        created_by=data["created_by"],
        visibility=data["visibility"],
        title=data["title"],
        status=data["status"],
        assignee_user_id=data["assignee_user_id"],
        progress_note=data["progress_note"],
        blocker_note=data["blocker_note"],
        depends_on_id=data["depends_on_id"],
        created_at=data["created_at"],
        updated_at=data["updated_at"],
        closed_at=data["closed_at"],
        due_at=data["due_at"],
        due_has_time=bool(data["due_has_time"]),
        due_reminded_at=data["due_reminded_at"],
    )


class PostgresWorkItemRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def create(
        self,
        *,
        chat_id: int,
        thread_id: int,
        created_by: int,
        visibility: str,
        title: str,
        status: str = "open",
        assignee_user_id: int | None = None,
        progress_note: str | None = None,
        blocker_note: str | None = None,
        depends_on_id: int | None = None,
        due_at: datetime | None = None,
        due_has_time: bool = False,
    ) -> WorkItem:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO work_items (
                            chat_id, thread_id, created_by, visibility, title, status,
                            assignee_user_id, progress_note, blocker_note, depends_on_id,
                            due_at, due_has_time, created_at, updated_at, closed_at
                        ) VALUES (
                            :chat_id, :thread_id, :created_by, :visibility, :title, :status,
                            :assignee_user_id, :progress_note, :blocker_note, :depends_on_id,
                            :due_at, :due_has_time, now(), now(), NULL
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "thread_id": thread_id,
                        "created_by": created_by,
                        "visibility": visibility,
                        "title": title,
                        "status": status,
                        "assignee_user_id": assignee_user_id,
                        "progress_note": progress_note,
                        "blocker_note": blocker_note,
                        "depends_on_id": depends_on_id,
                        "due_at": due_at,
                        "due_has_time": due_has_time,
                    },
                )
            ).one()
            return _item(row)

    async def get(self, item_id: int) -> WorkItem | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text("SELECT * FROM work_items WHERE id = :id"),
                    {"id": item_id},
                )
            ).first()
            return _item(row) if row else None

    async def list_in_thread(self, chat_id: int, thread_id: int) -> list[WorkItem]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM work_items
                        WHERE chat_id = :chat_id AND thread_id = :thread_id
                        ORDER BY id
                        """
                    ),
                    {"chat_id": chat_id, "thread_id": thread_id},
                )
            ).all()
            return [_item(row) for row in rows]

    async def save(self, item: WorkItem) -> WorkItem:
        closed_at: datetime | None = item.closed_at
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE work_items SET
                            visibility = :visibility,
                            title = :title,
                            status = :status,
                            assignee_user_id = :assignee_user_id,
                            progress_note = :progress_note,
                            blocker_note = :blocker_note,
                            depends_on_id = :depends_on_id,
                            due_at = :due_at,
                            due_has_time = :due_has_time,
                            due_reminded_at = CASE
                                WHEN due_at IS DISTINCT FROM :due_at
                                  OR due_has_time IS DISTINCT FROM :due_has_time
                                THEN NULL
                                ELSE due_reminded_at
                            END,
                            closed_at = :closed_at,
                            updated_at = now()
                        WHERE id = :id
                        RETURNING *
                        """
                    ),
                    {
                        "id": item.id,
                        "visibility": item.visibility,
                        "title": item.title,
                        "status": item.status,
                        "assignee_user_id": item.assignee_user_id,
                        "progress_note": item.progress_note,
                        "blocker_note": item.blocker_note,
                        "depends_on_id": item.depends_on_id,
                        "due_at": item.due_at,
                        "due_has_time": item.due_has_time,
                        "closed_at": closed_at,
                    },
                )
            ).one()
            return _item(row)

    async def take_if_open(self, item_id: int, assignee_user_id: int) -> WorkItem | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE work_items SET
                            assignee_user_id = :assignee_user_id,
                            status = CASE WHEN status = 'open' THEN 'doing' ELSE status END,
                            updated_at = now()
                        WHERE id = :id
                          AND status IN ('open', 'doing', 'blocked')
                        RETURNING *
                        """
                    ),
                    {"id": item_id, "assignee_user_id": assignee_user_id},
                )
            ).first()
            return _item(row) if row else None

    async def close_if_open(self, item_id: int, closed_at: datetime) -> WorkItem | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE work_items SET
                            status = 'done',
                            closed_at = :closed_at,
                            updated_at = now()
                        WHERE id = :id
                          AND status IN ('open', 'doing', 'blocked')
                        RETURNING *
                        """
                    ),
                    {"id": item_id, "closed_at": closed_at},
                )
            ).first()
            return _item(row) if row else None

    async def dependents_of(self, item_id: int) -> list[WorkItem]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM work_items
                        WHERE depends_on_id = :id
                        ORDER BY id
                        """
                    ),
                    {"id": item_id},
                )
            ).all()
            return [_item(row) for row in rows]

    async def list_pending_reminders(self) -> list[WorkItem]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM work_items
                        WHERE due_at IS NOT NULL
                          AND due_reminded_at IS NULL
                          AND status IN ('open', 'doing', 'blocked')
                        ORDER BY due_at, id
                        """
                    )
                )
            ).all()
            return [_item(row) for row in rows]

    async def claim_due_reminder(
        self,
        item_id: int,
        *,
        due_at: datetime | None,
        due_has_time: bool,
    ) -> WorkItem | None:
        if due_at is None:
            return None
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE work_items
                        SET due_reminded_at = now(), updated_at = now()
                        WHERE id = :id
                          AND due_reminded_at IS NULL
                          AND due_at = :due_at
                          AND due_has_time = :due_has_time
                          AND status IN ('open', 'doing', 'blocked')
                        RETURNING *
                        """
                    ),
                    {
                        "id": item_id,
                        "due_at": due_at,
                        "due_has_time": due_has_time,
                    },
                )
            ).first()
            return _item(row) if row else None

    async def release_due_reminder(self, item_id: int) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    UPDATE work_items
                    SET due_reminded_at = NULL, updated_at = now()
                    WHERE id = :id
                    """
                ),
                {"id": item_id},
            )

    async def delete_private_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM work_items
                    WHERE visibility = 'private'
                      AND (created_by = :user_id OR assignee_user_id = :user_id)
                    """
                ),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)

    async def unassign_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    UPDATE work_items
                    SET assignee_user_id = NULL, updated_at = now()
                    WHERE assignee_user_id = :user_id
                    """
                ),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)
