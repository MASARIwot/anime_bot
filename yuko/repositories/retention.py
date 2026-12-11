"""Age-based deletes for retention. Facts are never removed here."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.repositories._session import SessionOwner


class PostgresRetentionRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def delete_reports_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM reports
                    WHERE created_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": days},
            )
            return int(result.rowcount or 0)

    async def delete_warns_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM warns
                    WHERE created_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": days},
            )
            return int(result.rowcount or 0)

    async def delete_feedback_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM feedback
                    WHERE created_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": days},
            )
            return int(result.rowcount or 0)

    async def delete_ops_events_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM ops_events
                    WHERE created_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": days},
            )
            return int(result.rowcount or 0)

    async def delete_watch_runs_older_than(self, *, days: int) -> int:
        async with self.session_scope() as session:
            result = await session.execute(
                text(
                    """
                    DELETE FROM watch_runs
                    WHERE started_at < now() - CAST(:days AS integer) * interval '1 day'
                    """
                ),
                {"days": days},
            )
            return int(result.rowcount or 0)

    async def count_facts(self) -> int:
        async with self.session_scope() as session:
            value = await session.scalar(text("SELECT COUNT(*) FROM facts"))
            return int(value or 0)
