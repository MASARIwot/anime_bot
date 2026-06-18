from __future__ import annotations

import aiohttp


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

    results: list[dict[str, str]] = []
    seen: set[str] = set()

    abstract = (data.get("AbstractText") or "").strip()
    abstract_url = (data.get("AbstractURL") or "").strip()
    heading = (data.get("Heading") or "").strip()
    if abstract and abstract_url:
        key = f"{heading}|{abstract_url}"
        seen.add(key)
        results.append({
            "title": heading or "Result",
            "snippet": abstract,
            "url": abstract_url,
        })

    def _append_topic(item: dict):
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

    for item in data.get("RelatedTopics", []):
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


async def build_web_context(query: str, limit: int = 4) -> str:
    try:
        results = await search_web(query, limit=limit)
    except Exception as e:
        return f"[Web search unavailable: {e}]"

    if not results:
        return "[Web search found no clear results]"

    lines = [f"[Live web results for: {query}]"]
    for i, item in enumerate(results, start=1):
        lines.append(f"{i}. {item['title']}\\n{item['snippet']}\\nSource: {item['url']}")
    return "\\n".join(lines)
