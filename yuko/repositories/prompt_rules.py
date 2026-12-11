from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.ops import PromptRule
from yuko.repositories._session import SessionOwner


class PromptRuleRepository(Protocol):
    async def list_active(self) -> list[PromptRule]: ...


def _rule(row: object) -> PromptRule:
    data = row._mapping  # type: ignore[attr-defined]
    return PromptRule(
        id=data["id"],
        body=data["body"],
        active=data["active"],
        source=data["source"],
        created_at=data["created_at"],
    )


class PostgresPromptRuleRepository(SessionOwner):
    """Read active rules. Writes stay a later step."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def list_active(self) -> list[PromptRule]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT * FROM prompt_rules WHERE active = true ORDER BY id")
                )
            ).all()
            return [_rule(row) for row in rows]
