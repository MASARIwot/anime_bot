"""Session handling shared by Postgres repositories."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class SessionOwner:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        self._factory = session_factory
        self._session = session

    @asynccontextmanager
    async def session_scope(self) -> AsyncIterator[AsyncSession]:
        if self._session is not None:
            yield self._session
            return
        async with self._factory() as session:
            async with session.begin():
                yield session


def embedding_list(value: Any) -> list[float] | None:
    if value is None:
        return None
    return [float(item) for item in value]


def row_dict(row: Mapping[str, Any]) -> dict[str, Any]:
    return dict(row)
