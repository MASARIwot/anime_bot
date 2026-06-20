from __future__ import annotations

import re
from urllib.parse import parse_qs, unquote, urlparse

import aiohttp

_SEARCH_COMMAND_WORDS = {
    "google",
    "search",
    "find",
    "look",
    "up",
    "пошукай",
    "погугли",
    "гугл",
    "знайди",
    "юко",
    "yuko",
}


def normalize_query(query: str) -> str:
    """Remove command words so only the informational part remains."""
    raw_tokens = re.split(r"\s+", (query or "").strip().lower())
    cleaned_tokens = []
    for token in raw_tokens:
        token = re.sub(r"^[^\wа-яіїєґ']+|[^\wа-яіїєґ']+$", "", token)
        if not token or token in _SEARCH_COMMAND_WORDS:
            continue
        cleaned_tokens.append(token)
    return " ".join(cleaned_tokens).strip()


async def search_web(query: str, limit: int = 5) -> list[dict[str, str]]:
    """Fetch lightweight web snippets from DuckDuckGo Instant Answer API."""
    url = "https://api.duckduckgo.com/"
    params = {
        "q": query,
        "format": "json",
        "no_redirect": "1",
        "no_html": "1",
        "skip_disambig": "1",
    }

    timeout = aiohttp.ClientTimeout(total=8)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, params=params) as response:
            response.raise_for_status()
            data = await response.json(content_type=None)

    if not isinstance(data, dict):
        return []

    results: list[dict[str, str]] = []
    seen: set[str] = set()

    abstract = (data.get("AbstractText") or "").strip()
    abstract_url = (data.get("AbstractURL") or "").strip()
    heading = (data.get("Heading") or "").strip()
    if abstract and abstract_url:
        key = f"{heading}|{abstract_url}"
        seen.add(key)
        results.append(
            {
                "title": heading or "Result",
                "snippet": abstract,
                "url": abstract_url,
            }
        )

    def _append_topic(item: dict):
        if not isinstance(item, dict):
            return
        text = (item.get("Text") or "").strip()
        url = (item.get("FirstURL") or "").strip()
        if not text or not url:
            return
        title = text.split(" - ", 1)[0].strip()
        key = f"{title}|{url}"
        if key in seen:
            return
        seen.add(key)
        results.append({"title": title or "Result", "snippet": text, "url": url})

    related_topics = data.get("RelatedTopics") or []
    if not isinstance(related_topics, list):
        related_topics = []

    for item in related_topics:
        if not isinstance(item, dict):
            continue
        topics = item.get("Topics")
        if isinstance(topics, list):
            for sub_item in topics:
                _append_topic(sub_item)
                if len(results) >= limit:
                    return results[:limit]
        else:
            _append_topic(item)
            if len(results) >= limit:
                return results[:limit]

    return results[:limit]


def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&amp;", "&").replace("&quot;", '"').replace("&#x27;", "'")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _extract_real_url(href: str) -> str:
    if not href:
        return ""
    parsed = urlparse(href)
    params = parse_qs(parsed.query)
    if "uddg" in params and params["uddg"]:
        return unquote(params["uddg"][0])
    return href


async def search_web_html(query: str, limit: int = 5) -> list[dict[str, str]]:
    """Fallback parser for DuckDuckGo HTML results when instant API is empty."""
    url = "https://html.duckduckgo.com/html/"
    timeout = aiohttp.ClientTimeout(total=10)
    headers = {
        "User-Agent": "Mozilla/5.0",
    }

    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        async with session.post(url, data={"q": query}) as response:
            response.raise_for_status()
            html = await response.text()

    # Capture result links and snippets from DDG HTML layout.
    link_matches = re.findall(
        r'<a[^>]*class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    snippet_matches = re.findall(
        r'<a[^>]*class="result__snippet"[^>]*>(.*?)</a>',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )

    results: list[dict[str, str]] = []
    for idx, (href, title_html) in enumerate(link_matches):
        title = _strip_html(title_html)
        snippet = (
            _strip_html(snippet_matches[idx]) if idx < len(snippet_matches) else ""
        )
        real_url = _extract_real_url(href)
        if not title or not real_url:
            continue
        results.append(
            {
                "title": title,
                "snippet": snippet or title,
                "url": real_url,
            }
        )
        if len(results) >= limit:
            break

    return results


async def build_web_context(query: str, limit: int = 4) -> str:
    normalized_query = normalize_query(query)

    try:
        results = await search_web(query, limit=limit)
        if (
            not results
            and normalized_query
            and normalized_query != query.strip().lower()
        ):
            results = await search_web(normalized_query, limit=limit)
        if not results:
            results = await search_web_html(normalized_query or query, limit=limit)
    except Exception as e:
        return f"[Web search unavailable: {e}]"

    if not results:
        return "[Web search found no clear results]"

    title_query = normalized_query or query
    lines = [f"[Live web results for: {title_query}]"]
    for i, item in enumerate(results, start=1):
        lines.append(
            f"{i}. {item['title']}\\n{item['snippet']}\\nSource: {item['url']}"
        )
    return "\\n".join(lines)
