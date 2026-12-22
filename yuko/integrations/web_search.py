"""DuckDuckGo instant answer, then HTML fallback. No Telegram types."""

from __future__ import annotations

import logging
import re
from typing import Protocol
from urllib.parse import parse_qs, unquote, urlparse

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

_SEARCH_COMMAND_WORDS = {
    "google",
    "search",
    "find",
    "look",
    "up",
    "пошукай",
    "погугли",
    "погугліть",
    "загугли",
    "гугл",
    "знайди",
    "знайдіть",
    "юко",
    "yuko",
}


class WebSearch(Protocol):
    async def results(self, query: str, limit: int = 5) -> list[dict[str, str]]: ...

    async def context(self, query: str, limit: int = 4) -> str: ...


def normalize_query(query: str) -> str:
    raw_tokens = re.split(r"\s+", (query or "").strip().lower())
    cleaned: list[str] = []
    for token in raw_tokens:
        token = re.sub(r"^[^\wа-яіїєґ']+|[^\wа-яіїєґ']+$", "", token)
        if not token or token in _SEARCH_COMMAND_WORDS:
            continue
        cleaned.append(token)
    return " ".join(cleaned).strip()


def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&amp;", "&").replace("&quot;", '"').replace("&#x27;", "'")
    return re.sub(r"\s+", " ", text).strip()


def _real_url(href: str) -> str:
    if not href:
        return ""
    parsed = urlparse(href)
    params = parse_qs(parsed.query)
    if "uddg" in params and params["uddg"]:
        return unquote(params["uddg"][0])
    return href


class DuckDuckGoSearch:
    def __init__(self, *, session: aiohttp.ClientSession | None = None) -> None:
        self._session = session

    async def _instant(self, query: str, limit: int) -> list[dict[str, str]]:
        timeout = aiohttp.ClientTimeout(total=8)
        params = {
            "q": query,
            "format": "json",
            "no_redirect": "1",
            "no_html": "1",
            "skip_disambig": "1",
        }
        async with session_scope(
            self._session, timeout=timeout, session_cls=aiohttp.ClientSession
        ) as session:
            async with session.get(
                "https://api.duckduckgo.com/",
                params=params,
                **request_timeout_kwargs(self._session, timeout),
            ) as response:
                response.raise_for_status()
                data = await response.json(content_type=None)
        if not isinstance(data, dict):
            return []
        results: list[dict[str, str]] = []
        abstract = (data.get("AbstractText") or "").strip()
        abstract_url = (data.get("AbstractURL") or "").strip()
        heading = (data.get("Heading") or "").strip()
        if abstract and abstract_url:
            results.append({"title": heading or "Result", "snippet": abstract, "url": abstract_url})

        def append(item: object) -> None:
            if not isinstance(item, dict) or len(results) >= limit:
                return
            text = (item.get("Text") or "").strip()
            url = (item.get("FirstURL") or "").strip()
            if not text or not url:
                return
            results.append({"title": text.split(" - ", 1)[0].strip() or "Result", "snippet": text, "url": url})

        for item in data.get("RelatedTopics") or []:
            if not isinstance(item, dict):
                continue
            topics = item.get("Topics")
            if isinstance(topics, list):
                for sub in topics:
                    append(sub)
                    if len(results) >= limit:
                        return results[:limit]
            else:
                append(item)
            if len(results) >= limit:
                break
        return results[:limit]

    async def _html(self, query: str, limit: int) -> list[dict[str, str]]:
        timeout = aiohttp.ClientTimeout(total=10)
        headers = {"User-Agent": "Mozilla/5.0"}
        async with session_scope(
            self._session,
            timeout=timeout,
            headers=headers,
            session_cls=aiohttp.ClientSession,
        ) as session:
            async with session.post(
                "https://html.duckduckgo.com/html/",
                data={"q": query},
                headers=headers,
                **request_timeout_kwargs(self._session, timeout),
            ) as response:
                response.raise_for_status()
                html = await response.text()
        links = re.findall(
            r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            html,
            flags=re.IGNORECASE | re.DOTALL,
        )
        snippets = re.findall(
            r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>',
            html,
            flags=re.IGNORECASE | re.DOTALL,
        )
        results: list[dict[str, str]] = []
        for index, (href, title_html) in enumerate(links):
            title = _strip_html(title_html)
            snippet = _strip_html(snippets[index]) if index < len(snippets) else ""
            url = _real_url(href)
            if not title or not url:
                continue
            results.append({"title": title, "snippet": snippet or title, "url": url})
            if len(results) >= limit:
                break
        return results

    async def results(self, query: str, limit: int = 5) -> list[dict[str, str]]:
        # Instant Answer often 403s from datacenter/Mac egress; keep HTML as a
        # real fallback instead of aborting the whole search on that error.
        found: list[dict[str, str]] = []
        normalized = normalize_query(query)
        try:
            found = await self._instant(query, limit)
            if not found and normalized and normalized != query.strip().lower():
                found = await self._instant(normalized, limit)
        except Exception as exc:
            detail = str(exc).strip() or type(exc).__name__
            logger.warning("Web search instant failed: %s", detail)
            found = []
        if found:
            return found
        try:
            return await self._html(normalized or query, limit)
        except Exception as exc:
            detail = str(exc).strip() or type(exc).__name__
            logger.warning("Web search failed: %s", detail)
            return []

    async def context(self, query: str, limit: int = 4) -> str:
        found = await self.results(query, limit=limit)
        if not found:
            return "[Web search found no clear results]"
        title_query = normalize_query(query) or query
        lines = [f"[Live web results for: {title_query}]"]
        for index, item in enumerate(found, start=1):
            lines.append(f"{index}. {item['title']}\n{item['snippet']}\nSource: {item['url']}")
        return "\n".join(lines)
