"""Postgres store for the Telegraph account and documentation page paths."""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.docs import TelegraphDocsPage
from yuko.repositories._session import SessionOwner


class TelegraphDocsRepository(Protocol):
    async def get_access_token(self) -> str | None: ...

    async def save_access_token(self, access_token: str) -> None: ...

    async def list_pages(self) -> list[TelegraphDocsPage]: ...

    async def save_page(self, page: TelegraphDocsPage) -> None: ...

    async def delete_page(self, *, doc_id: str, language: str, page_index: int) -> None: ...


def _page(row: object) -> TelegraphDocsPage:
    data = row._mapping  # type: ignore[attr-defined]
    return TelegraphDocsPage(
        doc_id=data["doc_id"],
        language=data["language"],
        page_index=data["page_index"],
        path=data["path"],
        url=data["url"],
    )


class PostgresTelegraphDocsRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def get_access_token(self) -> str | None:
        async with self.session_scope() as session:
            token = await session.scalar(
                text("SELECT access_token FROM telegraph_account WHERE id = 1")
            )
            if token is None:
                return None
            cleaned = str(token).strip()
            return cleaned or None

    async def save_access_token(self, access_token: str) -> None:
        token = access_token.strip()
        if not token:
            return
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO telegraph_account (id, access_token, updated_at)
                    VALUES (1, :access_token, now())
                    ON CONFLICT (id) DO UPDATE
                    SET access_token = EXCLUDED.access_token,
                        updated_at = now()
                    """
                ),
                {"access_token": token},
            )

    async def list_pages(self) -> list[TelegraphDocsPage]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT doc_id, language, page_index, path, url
                        FROM telegraph_pages
                        ORDER BY doc_id, language, page_index
                        """
                    )
                )
            ).all()
            return [_page(row) for row in rows]

    async def save_page(self, page: TelegraphDocsPage) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    INSERT INTO telegraph_pages (
                        doc_id, language, page_index, path, url, updated_at
                    )
                    VALUES (
                        :doc_id, :language, :page_index, :path, :url, now()
                    )
                    ON CONFLICT (doc_id, language, page_index) DO UPDATE
                    SET path = EXCLUDED.path,
                        url = EXCLUDED.url,
                        updated_at = now()
                    """
                ),
                {
                    "doc_id": page.doc_id,
                    "language": page.language,
                    "page_index": page.page_index,
                    "path": page.path,
                    "url": page.url,
                },
            )

    async def delete_page(self, *, doc_id: str, language: str, page_index: int) -> None:
        async with self.session_scope() as session:
            await session.execute(
                text(
                    """
                    DELETE FROM telegraph_pages
                    WHERE doc_id = :doc_id
                      AND language = :language
                      AND page_index = :page_index
                    """
                ),
                {"doc_id": doc_id, "language": language, "page_index": page_index},
            )
