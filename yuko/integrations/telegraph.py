"""Minimal Telegraph HTTP client (api.telegra.ph). No Markdown package deps.

Requests send ``content`` as a UTF-8 JSON string so Cyrillic pages stay inside
Telegraph's 64 KiB cap.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

DEFAULT_TELEGRAPH_API = "https://api.telegra.ph"
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=12, connect=3, sock_read=8)
_USER_AGENT = "YukoCafeBot/1.0 (Telegraph docs publish)"

# Telegraph Node: str | {"tag": str, "attrs"?: dict, "children"?: list}
TelegraphNode = str | dict[str, Any]


class TelegraphError(RuntimeError):
    """Telegraph API returned ok=false or an unexpected payload."""


@dataclass(frozen=True, slots=True)
class TelegraphAccount:
    short_name: str
    author_name: str
    access_token: str
    author_url: str = ""


@dataclass(frozen=True, slots=True)
class TelegraphPage:
    path: str
    url: str
    title: str
    content: list[TelegraphNode] | None = None


class TelegraphClientProtocol(Protocol):
    async def create_account(
        self,
        *,
        short_name: str,
        author_name: str = "",
        author_url: str = "",
    ) -> TelegraphAccount: ...

    async def create_page(
        self,
        *,
        access_token: str,
        title: str,
        content: list[TelegraphNode],
        author_name: str = "",
        author_url: str = "",
    ) -> TelegraphPage: ...

    async def edit_page(
        self,
        *,
        access_token: str,
        path: str,
        title: str,
        content: list[TelegraphNode],
        author_name: str = "",
        author_url: str = "",
    ) -> TelegraphPage: ...

    async def get_page(
        self,
        *,
        path: str,
        return_content: bool = True,
    ) -> TelegraphPage: ...


class TelegraphClient:
    """Thin aiohttp wrapper around createAccount / createPage / editPage / getPage."""

    def __init__(
        self,
        *,
        api_base: str = DEFAULT_TELEGRAPH_API,
        timeout: aiohttp.ClientTimeout | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._api_base = (api_base or DEFAULT_TELEGRAPH_API).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._session = session

    async def create_account(
        self,
        *,
        short_name: str,
        author_name: str = "",
        author_url: str = "",
    ) -> TelegraphAccount:
        payload = {
            "short_name": short_name[:32],
            "author_name": (author_name or "")[:128],
            "author_url": (author_url or "")[:512],
        }
        result = await self._post("createAccount", payload)
        token = str(result.get("access_token") or "").strip()
        if not token:
            raise TelegraphError("createAccount returned no access_token")
        return TelegraphAccount(
            short_name=str(result.get("short_name") or short_name),
            author_name=str(result.get("author_name") or author_name),
            access_token=token,
            author_url=str(result.get("author_url") or author_url),
        )

    async def create_page(
        self,
        *,
        access_token: str,
        title: str,
        content: list[TelegraphNode],
        author_name: str = "",
        author_url: str = "",
    ) -> TelegraphPage:
        payload = {
            "access_token": access_token,
            "title": title[:256],
            "content": content,
            "author_name": (author_name or "")[:128],
            "author_url": (author_url or "")[:512],
            "return_content": False,
        }
        result = await self._post("createPage", payload)
        return _page_from_result(result)

    async def edit_page(
        self,
        *,
        access_token: str,
        path: str,
        title: str,
        content: list[TelegraphNode],
        author_name: str = "",
        author_url: str = "",
    ) -> TelegraphPage:
        payload = {
            "access_token": access_token,
            "path": path,
            "title": title[:256],
            "content": content,
            "author_name": (author_name or "")[:128],
            "author_url": (author_url or "")[:512],
            "return_content": False,
        }
        # Path goes in the URL suffix form when present; body still carries fields.
        result = await self._post(f"editPage/{path}", payload)
        return _page_from_result(result)

    async def get_page(
        self,
        *,
        path: str,
        return_content: bool = True,
    ) -> TelegraphPage:
        payload = {
            "path": path,
            "return_content": return_content,
        }
        result = await self._post(f"getPage/{path}", payload)
        return _page_from_result(result, require_content=return_content)

    async def _post(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._api_base}/{method}"
        headers = {
            "User-Agent": _USER_AGENT,
            "Content-Type": "application/json",
        }
        try:
            async with session_scope(
                self._session,
                timeout=self._timeout,
                headers=headers,
                session_cls=aiohttp.ClientSession,
            ) as session:
                async with session.post(
                    url,
                    data=encode_telegraph_request(payload),
                    headers=headers,
                    **request_timeout_kwargs(self._session, self._timeout),
                ) as response:
                    try:
                        data = await response.json(content_type=None)
                    except Exception as exc:
                        raise TelegraphError(
                            f"Telegraph {method} returned non-JSON ({response.status})"
                        ) from exc
        except TelegraphError:
            raise
        except Exception as exc:
            logger.warning("Telegraph %s request failed: %s", method, exc)
            raise TelegraphError(f"Telegraph {method} request failed") from exc

        if not isinstance(data, dict):
            raise TelegraphError(f"Telegraph {method} returned unexpected payload")
        if not data.get("ok"):
            error = data.get("error") or f"HTTP {response.status}"
            raise TelegraphError(f"Telegraph {method} failed: {error}")
        result = data.get("result")
        if not isinstance(result, dict):
            raise TelegraphError(f"Telegraph {method} missing result")
        return result


def encode_telegraph_request(payload: dict[str, Any]) -> bytes:
    """Serialize a Telegraph request so ``content`` stays a UTF-8 JSON string.

    aiohttp ``json=`` uses ``json.dumps`` with ``ensure_ascii=True``, which turns
    Cyrillic into ``\\uXXXX``. Telegraph also re-counts a nested ``content``
    array in that escaped form. Sending ``content`` as an unescaped JSON string
    keeps the 64 KiB cap on the UTF-8 page the splitter already measured.
    """
    body = dict(payload)
    content = body.get("content")
    if isinstance(content, list):
        body["content"] = json.dumps(content, ensure_ascii=False)
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def _page_from_result(
    result: dict[str, Any], *, require_content: bool = False
) -> TelegraphPage:
    path = str(result.get("path") or "").strip()
    url = str(result.get("url") or "").strip()
    title = str(result.get("title") or "").strip()
    if not path or not url:
        raise TelegraphError("Telegraph page result missing path/url")
    content = _content_from_result(result.get("content"))
    if require_content and content is None:
        raise TelegraphError("Telegraph page result missing content")
    return TelegraphPage(path=path, url=url, title=title or path, content=content)


def _content_from_result(raw: Any) -> list[TelegraphNode] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise TelegraphError("Telegraph page content is not valid JSON") from exc
    if not isinstance(raw, list):
        raise TelegraphError("Telegraph page content is not a node list")
    return raw
