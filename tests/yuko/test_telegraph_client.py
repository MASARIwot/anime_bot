"""Telegraph HTTP client: UTF-8 content JSON, including Cyrillic."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from yuko.integrations.telegraph import TelegraphClient, encode_telegraph_request
from yuko.services.docs_markdown import markdown_title_and_nodes
from yuko.services.docs_pages import (
    TELEGRAPH_CONTENT_LIMIT,
    linked_page_nodes,
    split_telegraph_nodes,
    telegraph_payload_size,
)
from yuko.services.docs_publish import REPO_ROOT


def test_encode_telegraph_request_keeps_cyrillic_unescaped() -> None:
    content = [{"tag": "p", "children": ["Що вміє Юко"]}]
    encoded = encode_telegraph_request(
        {
            "access_token": "tok",
            "title": "Можливості",
            "content": content,
            "return_content": False,
        }
    )
    body = json.loads(encoded.decode("utf-8"))
    assert isinstance(body["content"], str)
    assert "Що вміє Юко" in body["content"]
    assert "\\u" not in encoded.decode("utf-8")
    assert json.loads(body["content"]) == content
    assert len(body["content"].encode("utf-8")) == telegraph_payload_size(content)
    escaped = json.dumps(content, ensure_ascii=True).encode("utf-8")
    assert len(escaped) > len(body["content"].encode("utf-8"))


def test_ukrainian_capabilities_utf8_fits_but_escaped_json_does_not() -> None:
    markdown = (REPO_ROOT / "docs" / "capabilities.uk.md").read_text(encoding="utf-8")
    _title, nodes = markdown_title_and_nodes(markdown)
    escaped = len(json.dumps(nodes, ensure_ascii=True).encode("utf-8"))
    assert escaped >= TELEGRAPH_CONTENT_LIMIT
    pages = _published_pages(nodes, language="uk")
    assert pages
    published_text = "".join(
        body["content"]
        for body in (_encoded_page(page, title="Що вміє Юко") for page in pages)
    )
    assert "Юко вміє сьогодні" in published_text
    for page in pages:
        utf8 = telegraph_payload_size(page)
        assert utf8 < TELEGRAPH_CONTENT_LIMIT
        body = _encoded_page(page, title="Що вміє Юко")
        assert isinstance(body["content"], str)
        assert len(body["content"].encode("utf-8")) == utf8


def _published_pages(nodes: list, *, language: str) -> list[list]:
    chunks = split_telegraph_nodes(nodes, language=language)
    if len(chunks) == 1:
        return chunks
    urls = [f"https://telegra.ph/Doc-{index + 1}" for index in range(len(chunks))]
    return linked_page_nodes(chunks, urls, language=language)


def _encoded_page(page: list, *, title: str) -> dict:
    encoded = encode_telegraph_request(
        {
            "access_token": "tok",
            "title": title,
            "content": page,
            "return_content": False,
        }
    )
    return json.loads(encoded.decode("utf-8"))


@pytest.mark.asyncio
async def test_create_page_posts_utf8_content_string() -> None:
    captured: dict[str, Any] = {}
    response = MagicMock()
    response.status = 200
    response.json = AsyncMock(
        return_value={
            "ok": True,
            "result": {
                "path": "Caps-Uk-1",
                "url": "https://telegra.ph/Caps-Uk-1",
                "title": "Що вміє Юко",
            },
        }
    )

    @asynccontextmanager
    async def _post(*args: Any, **kwargs: Any):
        captured["args"] = args
        captured["kwargs"] = kwargs
        yield response

    session = MagicMock()
    session.post = _post
    client = TelegraphClient(api_base="https://api.telegra.ph", session=session)
    content = [{"tag": "p", "children": ["Юко публікує українську сторінку."]}]
    with patch("aiohttp.ClientSession") as ctor:
        page = await client.create_page(
            access_token="tok",
            title="Що вміє Юко",
            content=content,
        )
        ctor.assert_not_called()

    assert page.path == "Caps-Uk-1"
    assert "json" not in captured["kwargs"]
    raw = captured["kwargs"]["data"]
    assert isinstance(raw, (bytes, bytearray))
    decoded = raw.decode("utf-8")
    assert "Юко публікує українську сторінку." in decoded
    assert "\\u" not in decoded
    body = json.loads(decoded)
    assert isinstance(body["content"], str)
    assert json.loads(body["content"]) == content
    assert captured["kwargs"]["headers"]["Content-Type"] == "application/json"


@pytest.mark.asyncio
async def test_get_page_returns_utf8_content() -> None:
    captured: dict[str, Any] = {}
    content = [{"tag": "p", "children": ["Наступна сторінка"]}]
    response = MagicMock()
    response.status = 200
    response.json = AsyncMock(
        return_value={
            "ok": True,
            "result": {
                "path": "Caps-Uk-1",
                "url": "https://telegra.ph/Caps-Uk-1",
                "title": "Що вміє Юко",
                "content": content,
            },
        }
    )

    @asynccontextmanager
    async def _post(*args: Any, **kwargs: Any):
        captured["args"] = args
        captured["kwargs"] = kwargs
        yield response

    session = MagicMock()
    session.post = _post
    client = TelegraphClient(api_base="https://api.telegra.ph", session=session)
    with patch("aiohttp.ClientSession") as ctor:
        page = await client.get_page(path="Caps-Uk-1", return_content=True)
        ctor.assert_not_called()

    assert page.path == "Caps-Uk-1"
    assert page.content == content
    raw = captured["kwargs"]["data"]
    body = json.loads(raw.decode("utf-8"))
    assert body["path"] == "Caps-Uk-1"
    assert body["return_content"] is True
