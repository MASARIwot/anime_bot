"""Operator /docs: gate + publish in-repo Markdown to Telegraph.

Always reads the current file from disk on each call so a deploy that updates
``docs/architecture.md`` is reflected immediately. Prefers ``editPage`` when an
access token and page path are known (stable telegra.ph URL); otherwise creates
a page (and remembers path/token in-process for later edits).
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
from yuko.services.operator_gate import MaintenanceOperatorGate
from yuko.settings import ConfigLoader

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUTHOR = "Yuko"
DEFAULT_SHORT_NAME = "YukoDocs"

# Operator catalog: id → relative path under the repo root.
DOC_CATALOG: dict[str, Path] = {
    "architecture": Path("docs/architecture.md"),
}


@dataclass(frozen=True, slots=True)
class DocsPublishResult:
    url: str
    path: str
    title: str
    mode: str  # "edit" | "create"
    doc_id: str


class DocsPublishService:
    """Operator /docs: ADMIN_IDS only inside MAINTENANCE_CHAT_ID."""

    def __init__(
        self,
        config: ConfigLoader,
        client: TelegraphClientProtocol | None = None,
        *,
        repo_root: Path | None = None,
        diagrams: DocsDiagramServiceProtocol | None = None,
        session: aiohttp.ClientSession | None = None,
        gate: MaintenanceOperatorGate | None = None,
    ) -> None:
        self._config = config
        self._gate = gate or MaintenanceOperatorGate(config)
        self._client: TelegraphClientProtocol = client or TelegraphClient(
            api_base=config.telegraph_api_base,
        )
        self._diagrams: DocsDiagramServiceProtocol = diagrams or DocsDiagramService(
            MermaidImageClient(session=session),
        )
        self._repo_root = (repo_root or REPO_ROOT).resolve()
        self._token = (config.telegraph_access_token or "").strip() or None
        self._paths: dict[str, str] = {}
        configured_path = (config.telegraph_docs_path or "").strip()
        if configured_path:
            self._paths["architecture"] = configured_path

    def allowed(self, *, user_id: int, chat_id: int) -> bool:
        return self._gate.allowed(user_id=user_id, chat_id=chat_id)

    def resolve_path(self, doc_id: str = "architecture") -> Path:
        relative = DOC_CATALOG.get(doc_id)
        if relative is None:
            raise FileNotFoundError(f"unknown doc id: {doc_id}")
        path = (self._repo_root / relative).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"doc file missing: {relative}")
        return path

    async def publish(self, doc_id: str = "architecture") -> DocsPublishResult:
        """Read Markdown from disk and create or edit a Telegraph page."""
        source = self.resolve_path(doc_id)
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
        known_path = self._paths.get(doc_id)

        if known_path:
            try:
                page = await self._client.edit_page(
                    access_token=token,
                    path=known_path,
                    title=title,
                    content=nodes,
                    author_name=author,
                )
                self._paths[doc_id] = page.path
                return DocsPublishResult(
                    url=page.url,
                    path=page.path,
                    title=page.title or title,
                    mode="edit",
                    doc_id=doc_id,
                )
            except TelegraphError as exc:
                logger.info("Telegraph edit failed for %s (%s); creating a new page", doc_id, exc)

        page = await self._client.create_page(
            access_token=token,
            title=title,
            content=nodes,
            author_name=author,
        )
        self._paths[doc_id] = page.path
        return DocsPublishResult(
            url=page.url,
            path=page.path,
            title=page.title or title,
            mode="create",
            doc_id=doc_id,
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
