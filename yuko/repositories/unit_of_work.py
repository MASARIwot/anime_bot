from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.repositories.chats import PostgresChatRepository
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.moderation import PostgresModerationRepository
from yuko.repositories.ops import PostgresOpsRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.prompt_rules import PostgresPromptRuleRepository
from yuko.repositories.summaries import PostgresSummaryRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.watch_tasks import PostgresWatchTaskRepository


class UnitOfWork:
    """One transaction shared by the Postgres repositories."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = session_factory
        self.session: AsyncSession | None = None

    async def __aenter__(self) -> UnitOfWork:
        self.session = self._factory()
        await self.session.begin()
        factory = self._factory
        session = self.session
        self.chats = PostgresChatRepository(factory, session)
        self.users = PostgresUserRepository(factory, session)
        self.messages = PostgresMessageRepository(factory, session)
        self.facts = PostgresFactRepository(factory, session)
        self.summaries = PostgresSummaryRepository(factory, session)
        self.pending_actions = PostgresPendingActionRepository(factory, session)
        self.watch_tasks = PostgresWatchTaskRepository(factory, session)
        self.moderation = PostgresModerationRepository(factory, session)
        self.menu = PostgresMenuRepository(factory, session)
        self.ops = PostgresOpsRepository(factory, session)
        self.prompt_rules = PostgresPromptRuleRepository(factory, session)
        return self

    async def commit(self) -> None:
        if self.session is not None:
            await self.session.commit()

    async def rollback(self) -> None:
        if self.session is not None:
            await self.session.rollback()

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self.session is None:
            return
        try:
            if exc_type is not None:
                await self.session.rollback()
            elif self.session.in_transaction():
                await self.session.commit()
        finally:
            await self.session.close()
            self.session = None
