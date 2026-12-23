from __future__ import annotations

import json
import secrets
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.watch import PendingAction
from yuko.repositories._session import SessionOwner


class PendingActionRepository(Protocol):
    async def add(
        self,
        *,
        kind: str,
        chat_id: int,
        expires_at: datetime,
        payload: dict[str, Any] | None = None,
        owner_user_id: int | None = None,
        thread_id: int = 0,
        prompt_message_id: int | None = None,
        action_id: str | None = None,
    ) -> PendingAction: ...

    async def get(self, action_id: str) -> PendingAction | None: ...

    async def consume(self, action_id: str) -> PendingAction | None: ...

    async def find_open_prompt(
        self, chat_id: int, owner_user_id: int, prompt_message_id: int
    ) -> PendingAction | None: ...

    async def find_open_for_user(
        self, chat_id: int, owner_user_id: int, thread_id: int = 0
    ) -> PendingAction | None: ...

    async def find_for_prompt(
        self, chat_id: int, prompt_message_id: int, *, kind: str
    ) -> PendingAction | None: ...

    async def set_prompt_message_id(self, action_id: str, prompt_message_id: int) -> None: ...

    async def merge_payload(self, action_id: str, patch: dict[str, Any]) -> None: ...

    async def list_open_for_owner(self, owner_user_id: int, kind: str | None = None) -> list[PendingAction]: ...

    async def list_open_in_chat(
        self, chat_id: int, thread_id: int = 0, kind: str | None = None
    ) -> list[PendingAction]: ...

    async def consume_if_owner(self, action_id: str, owner_user_id: int) -> PendingAction | None: ...

    async def delete_for_owner(self, owner_user_id: int) -> int: ...

    async def relocate(self, action_ids: list[str], chat_id: int, thread_id: int = 0) -> None: ...

    async def delete_expired(self, *, grace_days: int = 1) -> int: ...


def _pending(row: object) -> PendingAction:
    data = row._mapping  # type: ignore[attr-defined]
    payload = data["payload"] or {}
    return PendingAction(
        id=data["id"],
        kind=data["kind"],
        owner_user_id=data["owner_user_id"],
        chat_id=data["chat_id"],
        thread_id=data["thread_id"],
        payload=dict(payload),
        prompt_message_id=data["prompt_message_id"],
        expires_at=data["expires_at"],
        consumed_at=data["consumed_at"],
        created_at=data["created_at"],
    )


class PostgresPendingActionRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def add(
        self,
        *,
        kind: str,
        chat_id: int,
        expires_at: datetime,
        payload: dict[str, Any] | None = None,
        owner_user_id: int | None = None,
        thread_id: int = 0,
        prompt_message_id: int | None = None,
        action_id: str | None = None,
    ) -> PendingAction:
        token = action_id or secrets.token_urlsafe(8)
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO pending_actions (
                            id, kind, owner_user_id, chat_id, thread_id, payload,
                            prompt_message_id, expires_at, created_at
                        ) VALUES (
                            :id, :kind, :owner_user_id, :chat_id, :thread_id, CAST(:payload AS jsonb),
                            :prompt_message_id, :expires_at, now()
                        )
                        RETURNING *
                        """
                    ),
                    {
                        "id": token,
                        "kind": kind,
                        "owner_user_id": owner_user_id,
                        "chat_id": chat_id,
                        "thread_id": thread_id,
                        "payload": __import__("json").dumps(payload or {}),
                        "prompt_message_id": prompt_message_id,
                        "expires_at": expires_at,
                    },
                )
            ).one()
            return _pending(row)

    async def get(self, action_id: str) -> PendingAction | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text("SELECT * FROM pending_actions WHERE id = :id"),
                    {"id": action_id},
                )
            ).first()
            return _pending(row) if row else None

    async def consume(self, action_id: str) -> PendingAction | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE pending_actions
                        SET consumed_at = now()
                        WHERE id = :id AND consumed_at IS NULL AND expires_at > now()
                        RETURNING *
                        """
                    ),
                    {"id": action_id},
                )
            ).first()
            return _pending(row) if row else None

    async def find_open_prompt(
        self, chat_id: int, owner_user_id: int, prompt_message_id: int
    ) -> PendingAction | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM pending_actions
                        WHERE chat_id = :chat_id
                          AND owner_user_id = :owner_user_id
                          AND prompt_message_id = :prompt_message_id
                          AND consumed_at IS NULL
                          AND expires_at > now()
                        ORDER BY created_at DESC
                        LIMIT 1
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "owner_user_id": owner_user_id,
                        "prompt_message_id": prompt_message_id,
                    },
                )
            ).first()
            return _pending(row) if row else None

    async def find_open_for_user(
        self, chat_id: int, owner_user_id: int, thread_id: int = 0
    ) -> PendingAction | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM pending_actions
                        WHERE chat_id = :chat_id
                          AND owner_user_id = :owner_user_id
                          AND thread_id = :thread_id
                          AND consumed_at IS NULL
                          AND expires_at > now()
                        ORDER BY created_at DESC
                        LIMIT 1
                        """
                    ),
                    {
                        "chat_id": chat_id,
                        "owner_user_id": owner_user_id,
                        "thread_id": thread_id,
                    },
                )
            ).first()
            return _pending(row) if row else None

    async def find_for_prompt(
        self, chat_id: int, prompt_message_id: int, *, kind: str
    ) -> PendingAction | None:
        """The action bound to one bot message, even after its buttons expired.

        Rows stay until ``delete_expired`` removes them.
        """
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM pending_actions
                        WHERE chat_id = :chat_id
                          AND prompt_message_id = :prompt_message_id
                          AND kind = :kind
                        ORDER BY created_at DESC
                        LIMIT 1
                        """
                    ),
                    {"chat_id": chat_id, "prompt_message_id": prompt_message_id, "kind": kind},
                )
            ).first()
            return _pending(row) if row else None

    async def set_prompt_message_id(self, action_id: str, prompt_message_id: int) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text("UPDATE pending_actions SET prompt_message_id = :prompt WHERE id = :id"),
                {"id": action_id, "prompt": prompt_message_id},
            )

    async def merge_payload(self, action_id: str, patch: dict[str, Any]) -> None:
        """Add or replace top-level payload keys in one statement; other keys stay."""
        async with self.session_scope() as session:
            await session.execute(
                text(
                    "UPDATE pending_actions "
                    "SET payload = COALESCE(payload, '{}'::jsonb) || CAST(:patch AS jsonb) "
                    "WHERE id = :id"
                ),
                {"id": action_id, "patch": json.dumps(patch)},
            )

    async def list_open_for_owner(self, owner_user_id: int, kind: str | None = None) -> list[PendingAction]:
        clause = "AND kind = :kind" if kind else ""
        params: dict[str, object] = {"owner_user_id": owner_user_id}
        if kind:
            params["kind"] = kind
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        f"""
                        SELECT * FROM pending_actions
                        WHERE owner_user_id = :owner_user_id
                          AND consumed_at IS NULL
                          AND expires_at > now()
                          {clause}
                        ORDER BY created_at
                        """
                    ),
                    params,
                )
            ).all()
            return [_pending(row) for row in rows]

    async def list_open_in_chat(
        self, chat_id: int, thread_id: int = 0, kind: str | None = None
    ) -> list[PendingAction]:
        clause = "AND kind = :kind" if kind else ""
        params: dict[str, object] = {"chat_id": chat_id, "thread_id": thread_id}
        if kind:
            params["kind"] = kind
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        f"""
                        SELECT * FROM pending_actions
                        WHERE chat_id = :chat_id
                          AND thread_id = :thread_id
                          AND consumed_at IS NULL
                          AND expires_at > now()
                          {clause}
                        ORDER BY created_at
                        """
                    ),
                    params,
                )
            ).all()
            return [_pending(row) for row in rows]

    async def consume_if_owner(self, action_id: str, owner_user_id: int) -> PendingAction | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE pending_actions
                        SET consumed_at = now()
                        WHERE id = :id
                          AND owner_user_id = :owner_user_id
                          AND consumed_at IS NULL
                          AND expires_at > now()
                        RETURNING *
                        """
                    ),
                    {"id": action_id, "owner_user_id": owner_user_id},
                )
            ).first()
            return _pending(row) if row else None

    async def delete_for_owner(self, owner_user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM pending_actions WHERE owner_user_id = :owner_user_id"),
                {"owner_user_id": owner_user_id},
            )
            return int(result.rowcount or 0)

    async def relocate(self, action_ids: list[str], chat_id: int, thread_id: int = 0) -> None:
        if not action_ids:
            return
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    UPDATE pending_actions
                    SET chat_id = :chat_id, thread_id = :thread_id
                    WHERE id = ANY(:ids)
                    """
                ),
                {"chat_id": chat_id, "thread_id": thread_id, "ids": action_ids},
            )

    async def delete_expired(self, *, grace_days: int = 1) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM pending_actions
                    WHERE expires_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": grace_days},
            )
            return int(result.rowcount or 0)
