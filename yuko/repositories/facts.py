from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.memory import Fact
from yuko.repositories._session import SessionOwner


class FactRepository(Protocol):
    async def upsert(
        self,
        *,
        user_id: int,
        origin_chat_id: int,
        key: str,
        value: str,
        sensitivity: str,
        confirmed: bool,
        scope: str = "chat",
    ) -> Fact: ...

    async def get(self, user_id: int, origin_chat_id: int, key: str) -> Fact | None: ...

    async def get_by_id(self, fact_id: int, user_id: int) -> Fact | None: ...

    async def list_for_chat(self, user_id: int, origin_chat_id: int, *, confirmed_only: bool = True) -> list[Fact]: ...

    async def list_for_user(self, user_id: int) -> list[Fact]: ...

    async def delete(self, fact_id: int, user_id: int) -> bool: ...

    async def delete_unconfirmed(self, user_id: int, origin_chat_id: int, key: str) -> int: ...

    async def delete_for_user(self, user_id: int) -> int: ...


def _fact(row: object) -> Fact:
    data = row._mapping  # type: ignore[attr-defined]
    return Fact(
        id=data["id"],
        user_id=data["user_id"],
        origin_chat_id=data["origin_chat_id"],
        scope=data["scope"],
        key=data["key"],
        value=data["value"],
        sensitivity=data["sensitivity"],
        confirmed=data["confirmed"],
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


class PostgresFactRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def upsert(
        self,
        *,
        user_id: int,
        origin_chat_id: int,
        key: str,
        value: str,
        sensitivity: str,
        confirmed: bool,
        scope: str = "chat",
    ) -> Fact:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO facts (
                            user_id, origin_chat_id, scope, key, value, sensitivity,
                            confirmed, created_at, updated_at
                        ) VALUES (
                            :user_id, :origin_chat_id, :scope, :key, :value, :sensitivity,
                            :confirmed, now(), now()
                        )
                        ON CONFLICT (user_id, origin_chat_id, key) DO UPDATE SET
                            value = EXCLUDED.value,
                            sensitivity = EXCLUDED.sensitivity,
                            confirmed = EXCLUDED.confirmed,
                            scope = EXCLUDED.scope,
                            updated_at = now()
                        RETURNING *
                        """
                    ),
                    {
                        "user_id": user_id,
                        "origin_chat_id": origin_chat_id,
                        "scope": scope,
                        "key": key,
                        "value": value,
                        "sensitivity": sensitivity,
                        "confirmed": confirmed,
                    },
                )
            ).one()
            return _fact(row)

    async def get(self, user_id: int, origin_chat_id: int, key: str) -> Fact | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM facts
                        WHERE user_id = :user_id AND origin_chat_id = :origin_chat_id AND key = :key
                        """
                    ),
                    {"user_id": user_id, "origin_chat_id": origin_chat_id, "key": key},
                )
            ).first()
            return _fact(row) if row else None

    async def get_by_id(self, fact_id: int, user_id: int) -> Fact | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text("SELECT * FROM facts WHERE id = :id AND user_id = :user_id"),
                    {"id": fact_id, "user_id": user_id},
                )
            ).first()
            return _fact(row) if row else None

    async def list_for_chat(
        self, user_id: int, origin_chat_id: int, *, confirmed_only: bool = True
    ) -> list[Fact]:
        clause = "AND confirmed = true" if confirmed_only else ""
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        f"""
                        SELECT * FROM facts
                        WHERE user_id = :user_id AND origin_chat_id = :origin_chat_id {clause}
                        ORDER BY key
                        """
                    ),
                    {"user_id": user_id, "origin_chat_id": origin_chat_id},
                )
            ).all()
            return [_fact(row) for row in rows]

    async def list_for_user(self, user_id: int) -> list[Fact]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT * FROM facts WHERE user_id = :user_id ORDER BY origin_chat_id, key"),
                    {"user_id": user_id},
                )
            ).all()
            return [_fact(row) for row in rows]

    async def delete(self, fact_id: int, user_id: int) -> bool:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM facts WHERE id = :id AND user_id = :user_id"),
                {"id": fact_id, "user_id": user_id},
            )
            return bool(result.rowcount)

    async def delete_unconfirmed(self, user_id: int, origin_chat_id: int, key: str) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM facts
                    WHERE user_id = :user_id
                      AND origin_chat_id = :origin_chat_id
                      AND key = :key
                      AND confirmed = false
                    """
                ),
                {"user_id": user_id, "origin_chat_id": origin_chat_id, "key": key},
            )
            return int(result.rowcount or 0)

    async def delete_for_user(self, user_id: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM facts WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            return int(result.rowcount or 0)
