"""Telegraph HTTP client: UTF-8 content JSON, including Cyrillic."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from yuko.integrations.telegraph import TelegraphClient, encode_telegraph_request
from yuko.services.docs_markdown import markdown_title_and_nodes
from yuko.services.docs_pages import TELEGRAPH_CONTENT_LIMIT, telegraph_payload_size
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
    utf8 = telegraph_payload_size(nodes)
    escaped = len(json.dumps(nodes, ensure_ascii=True).encode("utf-8"))
    assert utf8 < TELEGRAPH_CONTENT_LIMIT
    assert escaped >= TELEGRAPH_CONTENT_LIMIT
    encoded = encode_telegraph_request(
        {
            "access_token": "tok",
            "title": "Що вміє Юко",
            "content": nodes,
            "return_content": False,
        }
    )
    body = json.loads(encoded.decode("utf-8"))
    assert isinstance(body["content"], str)
    assert "Юко вміє сьогодні" in body["content"]
    assert len(body["content"].encode("utf-8")) == utf8
    assert len(encoded) < TELEGRAPH_CONTENT_LIMIT + 512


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
