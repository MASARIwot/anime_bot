"""Public /docs: publish in-repo Markdown to Telegraph.

Always reads the current file from disk on each call so a deploy that updates
``docs/architecture.md`` or the capabilities pages is reflected immediately.
Capabilities ship in Ukrainian (``docs/capabilities.uk.md``, the default) and
English (``docs/capabilities.md``); each language has its own Telegraph page.
When the converted UTF-8 content JSON would exceed Telegraph's 64 KiB cap, the
same document is published across linked pages. Prefers ``editPage`` when an access token and
page path are known (stable telegra.ph URL); otherwise creates a page. The
account token and page paths are stored in Postgres when a store is injected,
so a restart reuses the same pages without server Telegraph settings. After a
restart, continuation paths are also recovered from the live first page's
next-page links. A linked continuation that cannot be read stops the
publish so a partial recovery cannot create a replacement tail.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

import aiohttp

from yuko.domain.docs import TelegraphDocsPage
from yuko.integrations.mermaid_images import MermaidImageClient
from yuko.integrations.telegraph import (
    TelegraphClient,
    TelegraphClientProtocol,
    TelegraphError,
    TelegraphNode,
    TelegraphPage,
)
from yuko.repositories.telegraph_docs import TelegraphDocsRepository
from yuko.services.docs_diagrams import DocsDiagramService, DocsDiagramServiceProtocol
from yuko.services.docs_markdown import markdown_title_and_nodes
from yuko.services.docs_pages import (
    TELEGRAPH_CONTENT_LIMIT,
    continuation_title,
    linked_page_nodes,
    next_continuation_path,
    retired_page_nodes,
    split_telegraph_nodes,
    telegraph_payload_size,
)
from yuko.settings import ConfigLoader

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUTHOR = "Yuko"
DEFAULT_SHORT_NAME = "YukoDocs"
_PUBLIC_PAGE_BASE = "https://telegra.ph"

# Public catalog: id → language → relative path under the repo root.
# The first language listed is the default variant for that doc.
DOC_CATALOG: dict[str, dict[str, Path]] = {
    "architecture": {"en": Path("docs/architecture.md")},
    "capabilities": {
        "uk": Path("docs/capabilities.uk.md"),
        "en": Path("docs/capabilities.md"),
    },
}


@dataclass(frozen=True, slots=True)
class DocsPublishResult:
    url: str
    path: str
    title: str
    mode: str  # "edit" | "create"
    doc_id: str
    language: str


class DocsPublishService:
    """Public /docs and /capabilities: any chat, any user. Telegraph publish of catalog Markdown."""

    def __init__(
        self,
        config: ConfigLoader,
        client: TelegraphClientProtocol | None = None,
        *,
        repo_root: Path | None = None,
        diagrams: DocsDiagramServiceProtocol | None = None,
        session: aiohttp.ClientSession | None = None,
        store: TelegraphDocsRepository | None = None,
    ) -> None:
        self._config = config
        self._client: TelegraphClientProtocol = client or TelegraphClient(
            api_base=config.telegraph_api_base,
        )
        self._diagrams: DocsDiagramServiceProtocol = diagrams or DocsDiagramService(
            MermaidImageClient(session=session),
        )
        self._store = store
        self._store_loaded = False
        self._repo_root = (repo_root or REPO_ROOT).resolve()
        self._token = (config.telegraph_access_token or "").strip() or None
        self._paths: dict[tuple[str, str, int], str] = {}
        self._urls: dict[tuple[str, str, int], str] = {}
        self._chain_ready: set[tuple[str, str]] = set()
        self._env_first_pages: set[tuple[str, str]] = set()
        self._stored_first_pages: dict[tuple[str, str], str] = {}
        self._lock = asyncio.Lock()
        configured = (
            ("architecture", "en", config.telegraph_docs_path),
            ("capabilities", "uk", config.telegraph_capabilities_path),
            ("capabilities", "en", config.telegraph_capabilities_en_path),
        )
        for doc_id, language, raw_path in configured:
            page_path = (raw_path or "").strip()
            if page_path:
                key = (doc_id, language, 0)
                self._paths[key] = page_path
                self._urls[key] = _public_url(page_path)
                self._env_first_pages.add((doc_id, language))

    @staticmethod
    def variant(doc_id: str, language: str | None = None) -> str:
        """Language variant served for ``language``; falls back to the doc's default."""
        variants = DOC_CATALOG.get(doc_id)
        if not variants:
            raise FileNotFoundError(f"unknown doc id: {doc_id}")
        if language in variants:
            return language
        return next(iter(variants))

    def resolve_path(self, doc_id: str = "architecture", language: str | None = None) -> Path:
        relative = DOC_CATALOG[doc_id][self.variant(doc_id, language)]
        path = (self._repo_root / relative).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"doc file missing: {relative}")
        return path

    async def publish(
        self, doc_id: str = "architecture", language: str | None = None
    ) -> DocsPublishResult:
        """Read Markdown from disk and create or edit that variant's Telegraph page(s)."""
        variant = self.variant(doc_id, language)
        source = self.resolve_path(doc_id, variant)
        markdown = source.read_text(encoding="utf-8")
        fallback = source.stem.replace("_", " ").replace("-", " ").title()
        diagram_urls = await self._diagrams.telegraph_urls(markdown)
        title, nodes = markdown_title_and_nodes(
            markdown,
            fallback_title=fallback,
            diagram_urls=diagram_urls,
        )
        author = (self._config.telegraph_author_name or DEFAULT_AUTHOR).strip() or DEFAULT_AUTHOR
        chunks = split_telegraph_nodes(nodes, language=variant)
        async with self._lock:
            await self._load_stored_state()
            token = await self._ensure_token(author_name=author)
            await self._recover_continuation_pages(doc_id, variant)
            published = await self._publish_chunks(
                doc_id=doc_id,
                language=variant,
                title=title,
                chunks=chunks,
                token=token,
                author=author,
            )
            await self._retire_extra_pages(
                doc_id=doc_id,
                language=variant,
                keep=len(published),
                first_url=published[0][0].url,
                token=token,
                author=author,
            )
            await self._persist_token(token)
            self._chain_ready.add((doc_id, variant))
        first_page, first_mode = published[0]
        return DocsPublishResult(
            url=first_page.url,
            path=first_page.path,
            title=first_page.title or title,
            mode=first_mode,
            doc_id=doc_id,
            language=variant,
        )

    async def _recover_continuation_pages(self, doc_id: str, language: str) -> None:
        """Reload continuation paths from the live first page after a restart."""
        first_path = self._paths.get((doc_id, language, 0))
        if not first_path:
            return
        # Keep paths this process already published. A failed first-page rewrite
        # can leave the live page pointing at an older continuation than memory.
        if (doc_id, language) in self._chain_ready:
            return
        seen = {first_path}
        path = first_path
        index = 0
        while True:
            try:
                page = await self._client.get_page(path=path, return_content=True)
            except TelegraphError as exc:
                logger.info(
                    "Telegraph getPage failed for %s/%s page %s (%s)",
                    doc_id,
                    language,
                    index,
                    exc,
                )
                if index == 0:
                    return
                raise
            if index > 0 and self._paths.get((doc_id, language, index)) != page.path:
                await self._remember_page(doc_id, language, index, page.path, page.url)
            next_path = next_continuation_path(page.content, language=language)
            if not next_path or next_path in seen:
                self._chain_ready.add((doc_id, language))
                return
            seen.add(next_path)
            index += 1
            path = next_path

    async def _publish_chunks(
        self,
        *,
        doc_id: str,
        language: str,
        title: str,
        chunks: list[list[TelegraphNode]],
        token: str,
        author: str,
    ) -> list[tuple[TelegraphPage, str]]:
        if len(chunks) == 1:
            page, mode = await self._upsert_page(
                doc_id=doc_id,
                language=language,
                page_index=0,
                title=title,
                content=chunks[0],
                token=token,
                author=author,
            )
            return [(page, mode)]

        first_key = (doc_id, language, 0)
        first_existed = first_key in self._paths
        pages: list[tuple[TelegraphPage, str] | None] = [None] * len(chunks)
        # Continuation pages first so a later failure cannot truncate a live first page.
        for index in range(1, len(chunks)):
            pages[index] = await self._upsert_page(
                doc_id=doc_id,
                language=language,
                page_index=index,
                title=continuation_title(title, index, len(chunks)),
                content=chunks[index],
                token=token,
                author=author,
            )
        if not first_existed:
            pages[0] = await self._upsert_page(
                doc_id=doc_id,
                language=language,
                page_index=0,
                title=title,
                content=chunks[0],
                token=token,
                author=author,
            )
        return await self._write_linked_pages(
            doc_id=doc_id,
            language=language,
            title=title,
            chunks=chunks,
            pages=pages,
            first_existed=first_existed,
            token=token,
            author=author,
        )

    async def _write_linked_pages(
        self,
        *,
        doc_id: str,
        language: str,
        title: str,
        chunks: list[list[TelegraphNode]],
        pages: list[tuple[TelegraphPage, str] | None],
        first_existed: bool,
        token: str,
        author: str,
    ) -> list[tuple[TelegraphPage, str]]:
        urls = self._known_urls(doc_id, language, len(chunks), pages)
        first_mode = "edit" if first_existed else (pages[0][1] if pages[0] else "create")
        written: list[tuple[TelegraphPage, str] | None] = [None] * len(chunks)
        for _attempt in range(2):
            linked = linked_page_nodes(chunks, urls, language=language)
            for content in linked:
                if telegraph_payload_size(content) >= TELEGRAPH_CONTENT_LIMIT:
                    raise TelegraphError("linked Telegraph page exceeds the 64 KiB cap")
            changed = False
            # Continuations first; rewrite the stable first page last.
            for index in [*range(1, len(chunks)), 0]:
                page, mode = await self._upsert_page(
                    doc_id=doc_id,
                    language=language,
                    page_index=index,
                    title=continuation_title(title, index, len(chunks)),
                    content=linked[index],
                    token=token,
                    author=author,
                )
                written[index] = (page, first_mode if index == 0 else mode)
                if page.url != urls[index]:
                    urls[index] = page.url
                    changed = True
            if not changed:
                return [item for item in written if item is not None]
        raise TelegraphError("Telegraph page URLs changed while linking pages")

    def _known_urls(
        self,
        doc_id: str,
        language: str,
        page_count: int,
        pages: list[tuple[TelegraphPage, str] | None],
    ) -> list[str]:
        urls: list[str] = []
        for index in range(page_count):
            published = pages[index]
            if published is not None:
                urls.append(published[0].url)
                continue
            remembered = self._urls.get((doc_id, language, index))
            if remembered:
                urls.append(remembered)
                continue
            path = self._paths.get((doc_id, language, index))
            if not path:
                raise TelegraphError(f"missing Telegraph URL for page {index}")
            urls.append(_public_url(path))
        return urls

    async def _retire_extra_pages(
        self,
        *,
        doc_id: str,
        language: str,
        keep: int,
        first_url: str,
        token: str,
        author: str,
    ) -> None:
        extra_indexes = sorted(
            index
            for stored_id, stored_language, index in self._paths
            if stored_id == doc_id and stored_language == language and index >= keep
        )
        stub = retired_page_nodes(language=language, first_url=first_url)
        stub_title = continuation_title("Docs", keep, keep + 1)
        for index in extra_indexes:
            path = self._paths.get((doc_id, language, index))
            if not path:
                continue
            try:
                await self._client.edit_page(
                    access_token=token,
                    path=path,
                    title=stub_title,
                    content=stub,
                    author_name=author,
                )
            except TelegraphError as exc:
                logger.info(
                    "Telegraph retire failed for %s/%s page %s (%s)",
                    doc_id,
                    language,
                    index,
                    exc,
                )
            self._paths.pop((doc_id, language, index), None)
            self._urls.pop((doc_id, language, index), None)
            await self._forget_stored_page(doc_id, language, index)

    async def _upsert_page(
        self,
        *,
        doc_id: str,
        language: str,
        page_index: int,
        title: str,
        content: list[TelegraphNode],
        token: str,
        author: str,
    ) -> tuple[TelegraphPage, str]:
        page_key = (doc_id, language, page_index)
        known_path = self._paths.get(page_key)
        if known_path:
            try:
                page = await self._client.edit_page(
                    access_token=token,
                    path=known_path,
                    title=title,
                    content=content,
                    author_name=author,
                )
            except TelegraphError as exc:
                logger.info(
                    "Telegraph edit failed for %s/%s page %s (%s); creating a new page",
                    doc_id,
                    language,
                    page_index,
                    exc,
                )
            else:
                await self._remember_page(doc_id, language, page_index, page.path, page.url)
                await self._persist_token(token)
                return page, "edit"

        page = await self._client.create_page(
            access_token=token,
            title=title,
            content=content,
            author_name=author,
        )
        await self._remember_page(doc_id, language, page_index, page.path, page.url)
        await self._persist_token(token)
        return page, "create"

    async def _load_stored_state(self) -> None:
        """Reload the stored Telegraph account and page paths after a restart."""
        if self._store is None or self._store_loaded:
            return
        try:
            if not self._token:
                stored_token = await self._store.get_access_token()
                if stored_token:
                    self._token = stored_token
            stored_pages = await self._store.list_pages()
            stored_first = {
                (page.doc_id, page.language): page.path
                for page in stored_pages
                if page.page_index == 0
            }
            self._stored_first_pages = stored_first
            skip_continuations = {
                (doc_id, language)
                for doc_id, language in self._env_first_pages
                if stored_first.get((doc_id, language))
                and stored_first[(doc_id, language)] != self._paths.get((doc_id, language, 0))
            }
            for stored in stored_pages:
                if stored.page_index > 0 and (stored.doc_id, stored.language) in skip_continuations:
                    continue
                key = (stored.doc_id, stored.language, stored.page_index)
                if key not in self._paths:
                    self._paths[key] = stored.path
                    self._urls[key] = stored.url
        except Exception as exc:
            logger.info("Telegraph store load failed (%s)", exc)
            raise TelegraphError("could not load stored Telegraph pages") from exc
        self._store_loaded = True

    async def _remember_page(
        self, doc_id: str, language: str, page_index: int, path: str, url: str
    ) -> None:
        key = (doc_id, language, page_index)
        self._paths[key] = path
        self._urls[key] = url
        if self._store is None:
            return
        stored_first = self._stored_first_pages.get((doc_id, language))
        current_first = self._paths.get((doc_id, language, 0))
        switching_chain = bool(
            stored_first and current_first and stored_first != current_first
        )
        if page_index > 0 and switching_chain:
            return
        if page_index == 0 and switching_chain:
            await self._persist_current_chain(doc_id, language, include_first=False)
            await self._save_stored_page(doc_id, language, page_index, path, url)
            self._stored_first_pages[(doc_id, language)] = path
            return
        await self._save_stored_page(doc_id, language, page_index, path, url)
        if page_index == 0:
            self._stored_first_pages[(doc_id, language)] = path

    async def _save_stored_page(
        self, doc_id: str, language: str, page_index: int, path: str, url: str
    ) -> None:
        if self._store is None:
            return
        try:
            await self._store.save_page(
                TelegraphDocsPage(
                    doc_id=doc_id,
                    language=language,
                    page_index=page_index,
                    path=path,
                    url=url,
                )
            )
        except Exception as exc:
            logger.info(
                "Telegraph store save failed for %s/%s page %s (%s)",
                doc_id,
                language,
                page_index,
                exc,
            )
            raise TelegraphError("could not store Telegraph page path") from exc

    async def _persist_current_chain(
        self, doc_id: str, language: str, *, include_first: bool = True
    ) -> None:
        if self._store is None:
            return
        current_indexes = {
            index
            for stored_id, stored_language, index in self._paths
            if stored_id == doc_id and stored_language == language
        }
        for index in sorted(current_indexes):
            if not include_first and index == 0:
                continue
            path = self._paths[(doc_id, language, index)]
            url = self._urls.get((doc_id, language, index)) or _public_url(path)
            await self._save_stored_page(doc_id, language, index, path, url)
        for stored in await self._store.list_pages():
            if (
                stored.doc_id == doc_id
                and stored.language == language
                and stored.page_index not in current_indexes
            ):
                await self._forget_stored_page(doc_id, language, stored.page_index)

    async def _forget_stored_page(self, doc_id: str, language: str, page_index: int) -> None:
        if self._store is None:
            return
        try:
            await self._store.delete_page(
                doc_id=doc_id, language=language, page_index=page_index
            )
        except Exception as exc:
            logger.info(
                "Telegraph store delete failed for %s/%s page %s (%s)",
                doc_id,
                language,
                page_index,
                exc,
            )
            raise TelegraphError("could not retire stored Telegraph page path") from exc

    async def _ensure_token(self, *, author_name: str) -> str:
        if self._token:
            return self._token
        account = await self._client.create_account(
            short_name=DEFAULT_SHORT_NAME,
            author_name=author_name,
        )
        self._token = account.access_token
        await self._persist_token(self._token)
        return self._token

    async def _persist_token(self, token: str) -> None:
        if self._store is None:
            return
        try:
            await self._store.save_access_token(token)
        except Exception:
            logger.info("Telegraph store token save failed")
            raise TelegraphError("could not store Telegraph account") from None


def _public_url(path: str) -> str:
    return f"{_PUBLIC_PAGE_BASE}/{path.lstrip('/')}"
