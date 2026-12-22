"""Mermaid diagram image URLs for operator /docs Telegraph pages."""

from __future__ import annotations

from contextlib import asynccontextmanager
import pytest

from yuko.integrations.mermaid_images import (
    MermaidImageClient,
    kroki_png_url,
    mermaid_ink_png_url,
)
from yuko.services.docs_diagrams import DocsDiagramService
from yuko.services.docs_mermaid import extract_mermaid_blocks, mermaid_digest

_PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png"


def test_extract_mermaid_skips_other_fences() -> None:
    markdown = (
        "# Title\n\n"
        "```python\nprint(1)\n```\n\n"
        "```mermaid\nflowchart LR\n  A-->B\n```\n"
    )
    blocks = extract_mermaid_blocks(markdown)
    assert len(blocks) == 1
    assert blocks[0].source == "flowchart LR\n  A-->B"
    assert blocks[0].digest == mermaid_digest("flowchart LR\n  A-->B")


def test_mermaid_ink_and_kroki_urls_are_https_png() -> None:
    source = "flowchart TB\n  A-->B"
    ink = mermaid_ink_png_url(source)
    kroki = kroki_png_url(source)
    assert ink.startswith("https://mermaid.ink/img/")
    assert "type=png" in ink
    assert "bgColor=" in ink
    assert kroki.startswith("https://kroki.io/mermaid/png/")
    assert mermaid_ink_png_url(source) == ink


class _FakeImageClient:
    def __init__(self, mapping: dict[str, str | None]) -> None:
        self.mapping = mapping
        self.calls: list[str] = []

    async def public_png_url(self, source: str) -> str | None:
        self.calls.append(source)
        return self.mapping.get(source)


@pytest.mark.asyncio
async def test_docs_diagram_service_maps_digest_to_url() -> None:
    source = "flowchart LR\n  A-->B"
    markdown = f"# T\n\n```mermaid\n{source}\n```\n"
    client = _FakeImageClient({source: "https://mermaid.ink/img/ok"})
    urls = await DocsDiagramService(client).telegraph_urls(markdown)
    assert urls == {mermaid_digest(source): "https://mermaid.ink/img/ok"}
    assert client.calls == [source]


@pytest.mark.asyncio
async def test_docs_diagram_service_omits_failed_renders() -> None:
    source = "flowchart LR\n  A-->B"
    markdown = f"# T\n\n```mermaid\n{source}\n```\n"
    client = _FakeImageClient({source: None})
    urls = await DocsDiagramService(client).telegraph_urls(markdown)
    assert urls == {}


class _ScriptedResponse:
    def __init__(self, status: int, payload: bytes) -> None:
        self.status = status
        self.headers = {"Content-Type": "image/png"}
        self.content = self
        self._payload = payload

    async def read(self, _n: int) -> bytes:
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _ScriptedSession:
    def __init__(self, responses: dict[str, _ScriptedResponse]) -> None:
        self.responses = responses
        self.gets: list[str] = []
        self.closed = False

    def get(self, url: str, **kwargs):
        self.gets.append(url)

        @asynccontextmanager
        async def _cm():
            yield self.responses[url]

        return _cm()


@pytest.mark.asyncio
async def test_mermaid_image_client_prefers_ink_png() -> None:
    source = "flowchart TB\n  Start-->End"
    ink = mermaid_ink_png_url(source)
    session = _ScriptedSession({ink: _ScriptedResponse(200, _PNG)})
    client = MermaidImageClient(session=session)  # type: ignore[arg-type]
    url = await client.public_png_url(source)
    assert url == ink
    assert session.gets == [ink]


@pytest.mark.asyncio
async def test_mermaid_image_client_falls_back_to_kroki() -> None:
    source = "flowchart TB\n  Start-->End"
    ink = mermaid_ink_png_url(source)
    kroki = kroki_png_url(source)
    session = _ScriptedSession(
        {
            ink: _ScriptedResponse(503, b"unavailable"),
            kroki: _ScriptedResponse(200, _PNG),
        }
    )
    client = MermaidImageClient(session=session)  # type: ignore[arg-type]
    url = await client.public_png_url(source)
    assert url == kroki
    assert session.gets == [ink, kroki]


@pytest.mark.asyncio
async def test_mermaid_image_client_rejects_non_png() -> None:
    source = "flowchart TB\n  Start-->End"
    ink = mermaid_ink_png_url(source)
    kroki = kroki_png_url(source)
    session = _ScriptedSession(
        {
            ink: _ScriptedResponse(200, b"<svg></svg>"),
            kroki: _ScriptedResponse(200, b"not-a-png"),
        }
    )
    client = MermaidImageClient(session=session)  # type: ignore[arg-type]
    assert await client.public_png_url(source) is None
