"""Read-only lookup of public Melvoice release posts.

``t.me/s/melvoice`` currently redirects away from the post list, so this
client reads the team's public Mastodon statuses and confirms a candidate
on the public ``t.me/melvoice/<id>`` page. It never reads private chats
and never posts.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

MELVOICE_USER_AGENT = "Yuko/1.0 (+https://github.com/MASARIwot/anime_bot)"
DEFAULT_MASTODON_API = "https://social.noleron.com"
DEFAULT_MASTODON_ACCT = "melvoice"
_CACHE_TTL_SECONDS = 300
_STATUS_LIMIT = 40
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=8, connect=3, sock_read=5)
_POST_URL = re.compile(r"^https://t\.me/melvoice/(\d+)$")
_EPISODE = re.compile(r"серія\s*0*(\d+)", re.IGNORECASE)
_DUB_LINK = re.compile(
    r"озвучення\s*[-–—:]\s*(https://t\.me/melvoice/\d+)",
    re.IGNORECASE,
)
_SUB_LINK = re.compile(
    r"[сc]убтитри\s*[-–—:]\s*(https://t\.me/melvoice/\d+)",
    re.IGNORECASE,
)
_TITLE_LINE = re.compile(
    r"(?P<title>[^\n]{4,120}?)\s*[/|]\s*(?P<english>[^\n/(]{2,80})\s*\((?:19|20)\d{2}\)"
)
_BROKEN_POST_URL = re.compile(r"https://\s*t\.me/melvoice/(\d+)", re.IGNORECASE)


def normalize_title(value: str) -> str:
    text = html.unescape(value or "").casefold()
    text = re.sub(r"\((?:19|20)\d{2}\)", " ", text)
    text = re.sub(r"[^\w\s]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def titles_match(left: str, right: str) -> bool:
    first = normalize_title(left)
    second = normalize_title(right)
    return bool(first) and first == second


def _plain_post_text(text: str) -> str:
    """Flatten a public announcement, including Mastodon split link spans."""
    plain = html.unescape(re.sub(r"<[^>]+>", "", text or ""))
    plain = _BROKEN_POST_URL.sub(r"https://t.me/melvoice/\1", plain)
    return re.sub(r"[ \t]+", " ", plain)


def _clean_captured_title(title: str) -> str:
    """Drop a leading banner so the remaining title can match exactly."""
    parts = [part.strip() for part in re.split(r"[^\w\s,:«»\"'()-]+", title or "") if part.strip()]
    return parts[-1] if parts else (title or "").strip(" 🎙◀️•-")


def parse_release_post(text: str) -> dict[str, Any] | None:
    """Return title, episode, and public post links from one announcement."""
    plain = _plain_post_text(text)
    episode_match = _EPISODE.search(plain)
    title_match = _TITLE_LINE.search(plain)
    if episode_match is None or title_match is None:
        return None
    dub = _DUB_LINK.search(plain)
    sub = _SUB_LINK.search(plain)
    if dub is None and sub is None:
        return None
    return {
        "title": _clean_captured_title(title_match.group("title")),
        "title_english": title_match.group("english").strip(),
        "episode": int(episode_match.group(1)),
        "dub_url": dub.group(1) if dub else "",
        "sub_url": sub.group(1) if sub else "",
    }


def confident_post_url(row: dict[str, Any], posts: list[dict[str, Any]]) -> str:
    """Pick one public post URL when title and episode match exactly once."""
    try:
        episode = int(row.get("episode"))
    except (TypeError, ValueError):
        return ""
    titles = [
        str(row.get("title_ukrainian") or "").strip(),
        str(row.get("title") or "").strip(),
        str(row.get("title_english") or "").strip(),
    ]
    kind = str(row.get("kind") or "dub")
    hits: list[str] = []
    for post in posts:
        if int(post.get("episode") or 0) != episode:
            continue
        post_titles = (str(post.get("title") or ""), str(post.get("title_english") or ""))
        if not any(titles_match(title, candidate) for title in titles for candidate in post_titles):
            continue
        raw = post.get("sub_url") if kind == "subtitles" else post.get("dub_url")
        url = str(raw or "")
        if _POST_URL.match(url) and url not in hits:
            hits.append(url)
    if len(hits) != 1:
        return ""
    return hits[0]


def post_confirms_release(description: str, row: dict[str, Any]) -> bool:
    plain = html.unescape(description or "")
    episode_match = _EPISODE.search(plain)
    try:
        episode = int(row.get("episode"))
    except (TypeError, ValueError):
        return False
    if episode_match is None or int(episode_match.group(1)) != episode:
        return False
    titles = [
        str(row.get("title_ukrainian") or "").strip(),
        str(row.get("title") or "").strip(),
        str(row.get("title_english") or "").strip(),
    ]
    parsed = parse_release_post(plain)
    page_titles = []
    if parsed is not None:
        page_titles.extend([str(parsed.get("title") or ""), str(parsed.get("title_english") or "")])
    title_match = _TITLE_LINE.search(plain)
    if title_match is not None:
        page_titles.extend([title_match.group("title"), title_match.group("english")])
    return any(
        titles_match(title, candidate)
        for title in titles
        for candidate in page_titles
        if title and candidate
    )


class MelvoiceChannelClient:
    """Attach public Melvoice post links to already ranked release rows."""

    def __init__(
        self,
        *,
        api_base: str = DEFAULT_MASTODON_API,
        account: str = DEFAULT_MASTODON_ACCT,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._api_base = api_base.rstrip("/")
        self._account = account
        self._session = session
        self._posts: list[dict[str, Any]] | None = None
        self._posts_at: datetime | None = None
        self._pages: dict[str, tuple[datetime, str]] = {}

    async def attach(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return []
        try:
            posts = await self._recent_posts()
        except Exception:
            logger.info("Melvoice channel lookup failed")
            return [dict(row) for row in rows]
        attached: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            url = confident_post_url(item, posts)
            if url and await self._confirm(url, item):
                item["telegram_url"] = url
                item["video_url"] = url
            attached.append(item)
        return attached

    async def _recent_posts(self) -> list[dict[str, Any]]:
        now = datetime.now()
        if (
            self._posts is not None
            and self._posts_at is not None
            and now - self._posts_at < timedelta(seconds=_CACHE_TTL_SECONDS)
        ):
            return self._posts
        account = await self._get_json(
            f"{self._api_base}/api/v1/accounts/lookup?{urlencode({'acct': self._account})}"
        )
        account_id = str((account or {}).get("id") or "").strip()
        if not account_id:
            return self._posts or []
        statuses = await self._get_json(
            f"{self._api_base}/api/v1/accounts/{account_id}/statuses?"
            f"{urlencode({'limit': _STATUS_LIMIT, 'exclude_replies': 'true'})}"
        )
        posts: list[dict[str, Any]] = []
        if isinstance(statuses, list):
            for status in statuses:
                if not isinstance(status, dict):
                    continue
                parsed = parse_release_post(str(status.get("content") or ""))
                if parsed:
                    posts.append(parsed)
        self._posts = posts
        self._posts_at = now
        return posts

    async def _confirm(self, url: str, row: dict[str, Any]) -> bool:
        if not _POST_URL.match(url):
            return False
        page = await self._get_text(url)
        if not page:
            return False
        match = re.search(r'property="og:description"\s+content="([^"]*)"', page)
        if match is None:
            match = re.search(r'content="([^"]*)"\s+property="og:description"', page)
        description = html.unescape(match.group(1)) if match else ""
        return post_confirms_release(description, row)

    async def _get_json(self, url: str) -> Any:
        text = await self._get_text(url, accept="application/json")
        if not text:
            return None
        try:
            import json

            return json.loads(text)
        except json.JSONDecodeError:
            return None

    async def _get_text(self, url: str, *, accept: str = "text/html") -> str:
        now = datetime.now()
        cached = self._pages.get(url)
        if cached and now - cached[0] < timedelta(seconds=_CACHE_TTL_SECONDS):
            return cached[1]
        headers = {"User-Agent": MELVOICE_USER_AGENT, "Accept": accept}
        try:
            async with session_scope(
                self._session,
                timeout=_REQUEST_TIMEOUT,
                session_cls=aiohttp.ClientSession,
            ) as session:
                async with session.get(
                    url,
                    headers=headers,
                    allow_redirects=False,
                    **request_timeout_kwargs(self._session, _REQUEST_TIMEOUT),
                ) as response:
                    if response.status != 200:
                        return ""
                    text = await response.text()
        except Exception:
            logger.info("Melvoice public read failed")
            return ""
        self._pages[url] = (now, text)
        return text
