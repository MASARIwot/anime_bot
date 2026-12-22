"""Turn Markdown Mermaid fences into Telegraph image URLs.

Application service: extract diagrams, ask the image adapter for a public PNG
URL, and return digest → URL for the Markdown converter. A miss stays a miss
(the converter keeps the fence as a ``pre`` block).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Protocol

from yuko.integrations.mermaid_images import DiagramImageClientProtocol, MermaidImageClient
from yuko.services.docs_mermaid import extract_mermaid_blocks

logger = logging.getLogger(__name__)


class DocsDiagramServiceProtocol(Protocol):
    async def telegraph_urls(self, markdown: str) -> dict[str, str]: ...


class DocsDiagramService:
    def __init__(self, client: DiagramImageClientProtocol | None = None) -> None:
        self._client: DiagramImageClientProtocol = client or MermaidImageClient()

    async def telegraph_urls(self, markdown: str) -> dict[str, str]:
        blocks = extract_mermaid_blocks(markdown)
        if not blocks:
            return {}
        unique: dict[str, str] = {}
        for block in blocks:
            unique.setdefault(block.digest, block.source)

        async def _resolve(digest: str, source: str) -> tuple[str, str | None]:
            url = await self._client.public_png_url(source)
            return digest, url

        resolved = await asyncio.gather(
            *(_resolve(digest, source) for digest, source in unique.items())
        )
        urls: dict[str, str] = {}
        for digest, url in resolved:
            if url:
                urls[digest] = url
            else:
                logger.warning("No public PNG for Mermaid digest %s", digest[:12])
        return urls
