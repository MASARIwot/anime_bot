"""Public /docs: publish in-repo Markdown to Telegraph.

Always reads the current file from disk on each call so a deploy that updates
``docs/architecture.md`` or the capabilities pages is reflected immediately.
Capabilities ship in Ukrainian (``docs/capabilities.uk.md``, the default) and
English (``docs/capabilities.md``); each language has its own Telegraph page.
Prefers ``editPage`` when an access token and page path are known (stable
telegra.ph URL); otherwise creates a page (and remembers path/token in-process
for later edits).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import aiohttp

from yuko.integrations.mermaid_images import MermaidImageClient
from yuko.integrations.telegraph import (
    TelegraphClient,
    TelegraphClientProtocol,
    TelegraphError,
)
from yuko.services.docs_diagrams import DocsDiagramService, DocsDiagramServiceProtocol
from yuko.services.docs_markdown import markdown_title_and_nodes
from yuko.settings import ConfigLoader

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUTHOR = "Yuko"
DEFAULT_SHORT_NAME = "YukoDocs"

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
    ) -> None:
        self._config = config
        self._client: TelegraphClientProtocol = client or TelegraphClient(
            api_base=config.telegraph_api_base,
        )
        self._diagrams: DocsDiagramServiceProtocol = diagrams or DocsDiagramService(
            MermaidImageClient(session=session),
        )
        self._repo_root = (repo_root or REPO_ROOT).resolve()
        self._token = (config.telegraph_access_token or "").strip() or None
        self._paths: dict[tuple[str, str], str] = {}
        configured = (
            ("architecture", "en", config.telegraph_docs_path),
            ("capabilities", "uk", config.telegraph_capabilities_path),
            ("capabilities", "en", config.telegraph_capabilities_en_path),
        )
        for doc_id, language, raw_path in configured:
            page_path = (raw_path or "").strip()
            if page_path:
                self._paths[(doc_id, language)] = page_path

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
        """Read Markdown from disk and create or edit that variant's Telegraph page."""
        variant = self.variant(doc_id, language)
        page_key = (doc_id, variant)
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

        token = await self._ensure_token(author_name=author)
        known_path = self._paths.get(page_key)

        if known_path:
            try:
                page = await self._client.edit_page(
                    access_token=token,
                    path=known_path,
                    title=title,
                    content=nodes,
                    author_name=author,
                )
                self._paths[page_key] = page.path
                return DocsPublishResult(
                    url=page.url,
                    path=page.path,
                    title=page.title or title,
                    mode="edit",
                    doc_id=doc_id,
                    language=variant,
                )
            except TelegraphError as exc:
                logger.info(
                    "Telegraph edit failed for %s/%s (%s); creating a new page", doc_id, variant, exc
                )

        page = await self._client.create_page(
            access_token=token,
            title=title,
            content=nodes,
            author_name=author,
        )
        self._paths[page_key] = page.path
        return DocsPublishResult(
            url=page.url,
            path=page.path,
            title=page.title or title,
            mode="create",
            doc_id=doc_id,
            language=variant,
        )

    async def _ensure_token(self, *, author_name: str) -> str:
        if self._token:
            return self._token
        account = await self._client.create_account(
            short_name=DEFAULT_SHORT_NAME,
            author_name=author_name,
        )
        self._token = account.access_token
        return self._token
