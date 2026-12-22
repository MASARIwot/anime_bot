"""Optional Fandom page-image helper (not the live Primarch attach path).

Wahapedia datasheets have no portraits. Fandom's MediaWiki ``pageimages`` API
can return thumbnail URLs, but the ``static.wikia.nocookie.net`` CDN is
Cloudflare-blocked from this egress and from Telegram ``sendPhoto`` — live café
Primarch cards use ``Gallery40kImageClient`` (``artwork.40k.gallery``) instead.
Kept for experiments / offline fixtures. A miss stays a miss — never invent art.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

DEFAULT_FANDOM_API = "https://warhammer40k.fandom.com/api.php"
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=3, sock_read=5)
_HEADERS = {
    "User-Agent": "YukoCatalog/1.0 (catalog browse; +https://warhammer40k.fandom.com)",
    "Accept": "application/json",
}

# Datasheet / café Latin name → Fandom article title (underscored).
WARHAMMER40K_PAGE_TITLES: dict[str, str] = {
    "Roboute Guilliman": "Roboute_Guilliman",
    "Lion El'Jonson": "Lion_El'Jonson",
    "Lion El’jonson": "Lion_El'Jonson",
    "Magnus The Red": "Magnus_the_Red",
    "Magnus the Red": "Magnus_the_Red",
    "Angron": "Angron",
    "Mortarion": "Mortarion",
    "Fulgrim": "Fulgrim",
}


class FandomPageImageClient:
    """Resolve a Fandom page thumbnail URL. Empty result is a miss."""

    def __init__(
        self,
        *,
        api_url: str = DEFAULT_FANDOM_API,
        timeout: aiohttp.ClientTimeout | None = None,
        title_map: dict[str, str] | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._api = (api_url or DEFAULT_FANDOM_API).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._session = session
        self._titles = title_map or dict(WARHAMMER40K_PAGE_TITLES)
        self._cache: dict[str, str | None] = {}

    def title_for(self, name: str) -> str | None:
        raw = (name or "").strip()
        if not raw:
            return None
        if raw in self._titles:
            return self._titles[raw]
        folded = raw.casefold()
        for key, title in self._titles.items():
            if key.casefold() == folded:
                return title
        return None

    async def image_url(self, name: str) -> str | None:
        title = self.title_for(name)
        if not title:
            return None
        if title in self._cache:
            return self._cache[title]
        url = await self._page_image(title)
        self._cache[title] = url
        return url

    async def _page_image(self, title: str) -> str | None:
        params = {
            "action": "query",
            "titles": title.replace("_", " "),
            "prop": "pageimages",
            "format": "json",
            "pithumbsize": "800",
        }
        # Prefer the underscored title when the space form 404s in titles=.
        query = "&".join(f"{key}={quote(str(value))}" for key, value in params.items())
        endpoint = f"{self._api}?{query}"
        try:
            async with session_scope(
                self._session,
                timeout=self._timeout,
                headers=_HEADERS,
                session_cls=aiohttp.ClientSession,
            ) as session:
                async with session.get(
                    endpoint,
                    headers=_HEADERS,
                    **request_timeout_kwargs(self._session, self._timeout),
                ) as response:
                    if response.status != 200:
                        logger.info("Fandom pageimages status %s", response.status)
                        return None
                    payload: Any = await response.json(content_type=None)
        except Exception as exc:
            logger.info("Fandom pageimages failed: %s", type(exc).__name__)
            return None
        pages = ((payload or {}).get("query") or {}).get("pages") or {}
        if not isinstance(pages, dict):
            return None
        for page in pages.values():
            if not isinstance(page, dict):
                continue
            if page.get("missing") is not None:
                continue
            thumb = page.get("thumbnail") if isinstance(page.get("thumbnail"), dict) else {}
            source = str(thumb.get("source") or "").strip()
            if source.startswith("http"):
                return source
        return None
