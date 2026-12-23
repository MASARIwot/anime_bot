from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.user import User
from yuko.repositories._session import SessionOwner


class UserRepository(Protocol):
    async def upsert(
        self,
        *,
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
        language_code: str | None = None,
    ) -> User: ...

    async def get(self, user_id: int) -> User | None: ...

    async def find_by_username(self, username: str) -> User | None: ...

    async def set_opt_out(self, user_id: int, opted_out: bool) -> User | None: ...

    async def set_preferred_language(self, user_id: int, language: str | None) -> User | None: ...


def _user(row: object) -> User:
    data = row._mapping  # type: ignore[attr-defined]
    return User(
        user_id=data["user_id"],
        username=data["username"],
        first_name=data["first_name"],
        language_code=data["language_code"],
        preferred_language=data["preferred_language"],
        opted_out=data["opted_out"],
        opted_out_at=data["opted_out_at"],
        created_at=data["created_at"],
        updated_at=data["updated_at"],
    )


class PostgresUserRepository(SessionOwner):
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
        username: str | None = None,
        first_name: str | None = None,
        language_code: str | None = None,
    ) -> User:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO users (user_id, username, first_name, language_code, created_at, updated_at)
                        VALUES (:user_id, :username, :first_name, :language_code, now(), now())
                        ON CONFLICT (user_id) DO UPDATE SET
                            username = EXCLUDED.username,
                            first_name = EXCLUDED.first_name,
                            language_code = EXCLUDED.language_code,
                            updated_at = now()
                        RETURNING *
                        """
                    ),
                    {
                        "user_id": user_id,
                        "username": username,
                        "first_name": first_name,
                        "language_code": language_code,
                    },
                )
            ).one()
            return _user(row)

    async def get(self, user_id: int) -> User | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(text("SELECT * FROM users WHERE user_id = :user_id"), {"user_id": user_id})
            ).first()
            return _user(row) if row else None

    async def find_by_username(self, username: str) -> User | None:
        handle = (username or "").lstrip("@").strip()
        if not handle:
            return None
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text("SELECT * FROM users WHERE lower(username) = lower(:username)"),
                    {"username": handle},
                )
            ).first()
            return _user(row) if row else None

    async def set_opt_out(self, user_id: int, opted_out: bool) -> User | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE users SET
                            opted_out = :opted_out,
                            opted_out_at = CASE WHEN :opted_out THEN now() ELSE NULL END,
                            updated_at = now()
                        WHERE user_id = :user_id
                        RETURNING *
                        """
                    ),
                    {"user_id": user_id, "opted_out": opted_out},
                )
            ).first()
            return _user(row) if row else None

    async def set_preferred_language(self, user_id: int, language: str | None) -> User | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE users SET preferred_language = :language, updated_at = now()
                        WHERE user_id = :user_id
                        RETURNING *
                        """
                    ),
                    {"user_id": user_id, "language": language},
                )
            ).first()
            return _user(row) if row else None
