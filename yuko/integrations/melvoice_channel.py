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
_STATUS_PAGE_CAP = 12
_PEERTUBE_SEARCH = "https://peertube.in.ua/api/v1/search/videos"
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=8, connect=3, sock_read=5)
_POST_URL = re.compile(r"^https://t\.me/melvoice/(\d+)$")
_EPISODE = re.compile(
    r"(?:серія|епізод)\s*0*(\d+)"
    r"|◀\ufe0f?\s*(?:\([^)]*\)\s*)?0*(\d+)\s*[-–—]"
    r"|(?:озвучення|субтитри)\)\s*0*(\d+)\s*[-–—]"
    r"|🎙\s*0*(\d+)\s*[-–—]",
    re.IGNORECASE,
)
_DUB_LINK = re.compile(
    r"озвучення\s*[-–—:]\s*(https://t\.me/melvoice/\d+)",
    re.IGNORECASE,
)
_SUB_LINK = re.compile(
    r"[сc]убтитри\s*[-–—:]\s*(https://t\.me/melvoice/\d+)",
    re.IGNORECASE,
)
_TITLE_LINE = re.compile(
    r"(?P<title>[^\n/|]{4,140}?)\s*[/|]\s*(?P<english>[^\n⚠🎙◀]{2,80}?)"
    r"(?:\s*\((?:19|20)\d{2}\))?(?=(?:[ \t]*\n|[ \t]*$|\s*[⚠🎙◀()]|\s*\(|\s+(?:Озвучення|Субтитри|[СC]убтитри)))"
)
_SEASON = re.compile(
    r"(?:сезон|season)\s*(\d+)|\b(ii|iii|iv|vi|vii|viii|ix)\b",
    re.IGNORECASE,
)
_ROMAN = {"ii": 2, "iii": 3, "iv": 4, "vi": 6, "vii": 7, "viii": 8, "ix": 9}
_PEERTUBE_ID = r"[A-Za-z0-9_-]+?(?=(?:[СC]убтитри|Озвучення|Дивитися)|[^A-Za-z0-9_-]|$)"
_PEERTUBE_URL = re.compile(rf"^https://peertube\.in\.ua/(?:w|videos/watch)/{_PEERTUBE_ID}$")
_PEERTUBE_IN_TEXT = re.compile(
    rf"https://peertube\.in\.ua/(?:w|videos/watch)/{_PEERTUBE_ID}",
    re.IGNORECASE,
)
_DUB_VIDEO = re.compile(
    rf"озвучення\s*[-–—:]\s*(https://peertube\.in\.ua/(?:w|videos/watch)/{_PEERTUBE_ID})",
    re.IGNORECASE,
)
_SUB_VIDEO = re.compile(
    rf"[сc]убтитри\s*[-–—:]\s*(https://peertube\.in\.ua/(?:w|videos/watch)/{_PEERTUBE_ID})",
    re.IGNORECASE,
)
_BROKEN_POST_URL = re.compile(r"https://\s*t\.me/melvoice/(\d+)", re.IGNORECASE)
_BROKEN_VIDEO_URL = re.compile(r"https://\s*peertube\.in\.ua/", re.IGNORECASE)


def normalize_title(value: str) -> str:
    text = html.unescape(value or "").casefold()
    text = re.sub(r"\((?:19|20)\d{2}\)", " ", text)
    text = re.sub(r"[^\w\s]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def titles_match(left: str, right: str) -> bool:
    first = normalize_title(left)
    second = normalize_title(right)
    return bool(first) and first == second


def season_number(value: str) -> int | None:
    """Read an explicit season marker. A missing marker is not season 1."""
    found = _SEASON.search(value or "")
    if found is None:
        return None
    if found.group(1):
        return int(found.group(1))
    return _ROMAN.get((found.group(2) or "").casefold())


def _stem_token(token: str) -> str:
    if len(token) > 4 and token[-1] in "иії":
        return token[:-1]
    return token


def titles_close(left: str, right: str) -> bool:
    """Match titles that differ by a plural or a short trailing phrase.

    Season markers still have to agree, so season 2 does not match season 1.
    """
    left_season = season_number(left)
    right_season = season_number(right)
    if left_season and right_season and left_season != right_season:
        return False
    if titles_match(left, right):
        return True
    left_tokens = [
        _stem_token(token)
        for token in normalize_title(left).split()
        if len(token) > 2 and token not in {"сезон", "season"} and not token.isdigit()
    ]
    right_tokens = [
        _stem_token(token)
        for token in normalize_title(right).split()
        if len(token) > 2 and token not in {"сезон", "season"} and not token.isdigit()
    ]
    if len(left_tokens) < 2 or len(right_tokens) < 2:
        return False
    shorter, longer = (
        (left_tokens, right_tokens)
        if len(left_tokens) <= len(right_tokens)
        else (right_tokens, left_tokens)
    )
    return set(shorter) <= set(longer)


def pick_mikai_match(post: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Choose one Mikai title for a studio post, or none when the hit is unclear."""
    post_titles = [
        str(post.get("title") or "").strip(),
        str(post.get("title_english") or "").strip(),
    ]
    hits: list[dict[str, Any]] = []
    for candidate in candidates:
        candidate_titles = [
            str(candidate.get("title_ukrainian") or candidate.get("title") or "").strip(),
            str(candidate.get("title_english") or "").strip(),
            str(candidate.get("title_original") or "").strip(),
        ]
        english = str(post.get("title_english") or "").strip()
        if english and any(
            titles_match(english, title)
            for title in candidate_titles
            if title
        ):
            hits.append(candidate)
            continue
        if any(
            titles_close(left, right)
            for left in post_titles
            for right in candidate_titles
            if left and right
        ):
            hits.append(candidate)
    english = str(post.get("title_english") or "").strip()
    exact = [
        hit
        for hit in hits
        if english
        and (
            titles_match(english, str(hit.get("title_english") or ""))
            or titles_match(english, str(hit.get("title_original") or ""))
        )
    ]
    if len(exact) == 1:
        return exact[0]
    post_season = season_number(str(post.get("title") or "")) or season_number(
        str(post.get("title_english") or "")
    )
    if post_season and post_season >= 2:
        seasonal = [
            hit
            for hit in hits
            if post_season
            in {
                season_number(str(hit.get("title_ukrainian") or hit.get("title") or "")),
                season_number(str(hit.get("title_english") or "")),
            }
        ]
        if len(seasonal) == 1:
            return seasonal[0]
        if seasonal:
            hits = seasonal
        elif len(hits) != 1:
            return None
    if len(hits) == 1:
        return hits[0]
    return None


def _plain_post_text(text: str) -> str:
    """Flatten a public announcement, including Mastodon split link spans."""
    broken = re.sub(r"(?i)<br\s*/?>|</p>", "\n", text or "")
    plain = html.unescape(re.sub(r"<[^>]+>", "", broken))
    plain = _BROKEN_POST_URL.sub(r"https://t.me/melvoice/\1", plain)
    plain = _BROKEN_VIDEO_URL.sub("https://peertube.in.ua/", plain)
    return re.sub(r"[ \t]+", " ", plain)


def _clean_captured_title(title: str) -> str:
    """Drop a leading banner so the remaining title can match exactly."""
    parts = [part.strip() for part in re.split(r"[^\w\s,:«»\"'()-]+", title or "") if part.strip()]
    cleaned = parts[-1] if parts else (title or "").strip(" 🎙◀️•-")
    return re.sub(
        r"^(?:повнометражний\s+)?фільм\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()


def _episode_number(match: re.Match[str]) -> int:
    return int(next(group for group in match.groups() if group))


def parse_release_posts(text: str) -> list[dict[str, Any]]:
    """Return one row per episode in a public announcement."""
    plain = _plain_post_text(text)
    title_match = _TITLE_LINE.search(plain)
    if title_match is None:
        return []
    marks = list(_EPISODE.finditer(plain))
    title = _clean_captured_title(title_match.group("title"))
    english = title_match.group("english").strip(" -–—#")
    rows: list[dict[str, Any]] = []
    spans = marks or [None]
    for index, mark in enumerate(spans):
        if mark is None:
            chunk = plain
            episode: int | None = None
        else:
            end = marks[index + 1].start() if index + 1 < len(marks) else len(plain)
            chunk = plain[mark.start() : end]
            episode = _episode_number(mark)
        dub = _DUB_LINK.search(chunk)
        sub = _SUB_LINK.search(chunk)
        if dub is None and sub is None:
            continue
        rows.append(
            {
                "title": title,
                "title_english": english,
                "episode": episode,
                "dub_url": dub.group(1) if dub else "",
                "sub_url": sub.group(1) if sub else "",
                "dub_video": (_DUB_VIDEO.search(chunk).group(1) if _DUB_VIDEO.search(chunk) else ""),
                "sub_video": (_SUB_VIDEO.search(chunk).group(1) if _SUB_VIDEO.search(chunk) else ""),
            }
        )
    return rows


def _post_video_url(text: str, kind: str) -> str:
    """Return the PeerTube link written on the studio post, if there is one."""
    plain = _plain_post_text(text)
    labeled = _SUB_VIDEO.search(plain) if kind == "subtitles" else _DUB_VIDEO.search(plain)
    if labeled is not None and _PEERTUBE_URL.match(labeled.group(1)):
        return labeled.group(1)
    found = [url for url in _PEERTUBE_IN_TEXT.findall(plain) if _PEERTUBE_URL.match(url)]
    unique = list(dict.fromkeys(found))
    if len(unique) == 1:
        return unique[0]
    return ""


def parse_release_post(text: str) -> dict[str, Any] | None:
    """Return the newest episode from one announcement."""
    rows = parse_release_posts(text)
    if not rows:
        return None
    return max(rows, key=lambda row: int(row["episode"] or 0))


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
        if not any(
            titles_close(title, candidate)
            and (season_number(title) or 1) == (season_number(candidate) or 1)
            for title in titles
            for candidate in post_titles
        ):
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
    raw_episode = row.get("episode")
    if raw_episode not in (None, ""):
        episode_match = _EPISODE.search(plain)
        try:
            episode = int(raw_episode)
        except (TypeError, ValueError):
            return False
        if episode_match is None or _episode_number(episode_match) != episode:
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
    if any(
        titles_close(title, candidate)
        and (season_number(title) or 1) == (season_number(candidate) or 1)
        for title in titles
        for candidate in page_titles
        if title and candidate
    ):
        return True
    if page_titles:
        return False
    page_norm = normalize_title(plain)
    page_season = season_number(plain) or 1
    return any(
        len(normalize_title(title).split()) >= 2
        and normalize_title(title) in page_norm
        and (season_number(title) or 1) == page_season
        for title in titles
        if title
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
        self._latest: dict[int, tuple[datetime, list[dict[str, Any]]]] = {}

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
                for parsed in parse_release_posts(str(status.get("content") or "")):
                    posts.append(parsed)
        self._posts = posts
        self._posts_at = now
        return posts

    async def latest_post_releases(self, limit: int = 8) -> list[dict[str, Any]] | None:
        """Newest confirmed studio releases, one title each, ordered by post date.

        ``None`` means the public post source could not be read. An empty list
        means the source was read and held no release posts.
        """
        wanted = max(1, limit)
        now = datetime.now()
        cached = self._latest.get(wanted)
        if cached and now - cached[0] < timedelta(seconds=_CACHE_TTL_SECONDS):
            return [dict(row) for row in cached[1]]
        try:
            rows = await self._collect_post_releases(wanted)
        except Exception:
            logger.info("Melvoice post list failed")
            return None
        if rows is None:
            return None
        self._latest[wanted] = (now, rows)
        return [dict(row) for row in rows]

    async def _collect_post_releases(self, limit: int) -> list[dict[str, Any]] | None:
        account = await self._get_json(
            f"{self._api_base}/api/v1/accounts/lookup?{urlencode({'acct': self._account})}"
        )
        account_id = str((account or {}).get("id") or "").strip()
        if not account_id:
            return None
        chosen: list[dict[str, Any]] = []
        seen: set[str] = set()
        max_id = ""
        for _page in range(_STATUS_PAGE_CAP):
            query = {"limit": _STATUS_LIMIT, "exclude_replies": "true"}
            if max_id:
                query["max_id"] = max_id
            statuses = await self._get_json(
                f"{self._api_base}/api/v1/accounts/{account_id}/statuses?{urlencode(query)}"
            )
            if not isinstance(statuses, list):
                return None if not chosen else chosen
            if not statuses:
                break
            for status in statuses:
                if not isinstance(status, dict):
                    continue
                parsed_rows = parse_release_posts(str(status.get("content") or ""))
                if not parsed_rows:
                    continue
                newest = max(parsed_rows, key=lambda row: int(row["episode"] or 0))
                key = normalize_title(str(newest.get("title") or ""))
                if not key or key in seen:
                    continue
                kind = "dub" if newest.get("dub_url") else "subtitles"
                telegram = str(newest.get("dub_url") or newest.get("sub_url") or "")
                row = {
                    "title": newest["title"],
                    "title_ukrainian": newest["title"],
                    "title_english": newest.get("title_english") or "",
                    "episode": newest["episode"],
                    "kind": kind,
                    "added_at": status.get("created_at") or "",
                    "telegram_url": telegram,
                }
                if not await self._confirm(telegram, row):
                    continue
                posted_video = str(
                    (newest.get("dub_video") if kind == "dub" else newest.get("sub_video")) or ""
                )
                if not _PEERTUBE_URL.match(posted_video):
                    posted_video = _post_video_url(str(status.get("content") or ""), kind)
                video = posted_video or await self._peertube_url(telegram, row)
                if video:
                    row["video_url"] = video
                seen.add(key)
                chosen.append(row)
                if len(chosen) >= limit:
                    return chosen
            max_id = str(statuses[-1].get("id") or "")
            if not max_id or len(statuses) < _STATUS_LIMIT:
                break
        return chosen

    async def _peertube_url(self, telegram_url: str, row: dict[str, Any]) -> str:
        page = await self._get_text(telegram_url)
        if "peertube" not in page.casefold():
            return ""
        title = str(row.get("title") or "").strip()
        if not title:
            return ""
        payload = await self._get_json(
            f"{_PEERTUBE_SEARCH}?{urlencode({'search': title, 'count': 8})}"
        )
        videos = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(videos, list):
            return ""
        raw_episode = row.get("episode")
        episode = None
        if raw_episode not in (None, ""):
            try:
                episode = int(raw_episode)
            except (TypeError, ValueError):
                return ""
        kind = str(row.get("kind") or "dub")
        hits: list[str] = []
        for video in videos:
            if not isinstance(video, dict):
                continue
            name = str(video.get("name") or "")
            url = str(video.get("url") or "").strip()
            if not _PEERTUBE_URL.match(url):
                continue
            if episode is not None:
                episode_match = _EPISODE.search(name)
                if episode_match is None or _episode_number(episode_match) != episode:
                    continue
            subtitled = "субтитр" in name.casefold()
            if kind == "subtitles" and not subtitled:
                continue
            if kind != "subtitles" and subtitled:
                continue
            if not titles_close(title, name) and normalize_title(title) not in normalize_title(name):
                continue
            if url not in hits:
                hits.append(url)
        if len(hits) != 1:
            return ""
        return hits[0]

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


async def supplement_post_releases(
    rows: list[dict[str, Any]],
    anime: Any,
) -> list[dict[str, Any]]:
    """Add a Mikai title link when one catalog hit matches the studio post."""
    search = getattr(anime, "search_many", None)
    if not callable(search):
        return [dict(row) for row in rows]
    filled: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        queries = [
            str(item.get("title_english") or "").strip(),
            str(item.get("title") or "").strip(),
        ]
        candidates: list[dict[str, Any]] = []
        seen: set[str] = set()
        for query in queries:
            if not query:
                continue
            try:
                found = await search(query, limit=5)
            except Exception:
                found = []
            for hit in found or []:
                if not isinstance(hit, dict):
                    continue
                key = str(hit.get("url") or hit.get("mikai_id") or hit.get("title") or "")
                if not key or key in seen:
                    continue
                seen.add(key)
                candidates.append(hit)
        match = pick_mikai_match(item, candidates)
        if match is not None:
            ukrainian = str(match.get("title_ukrainian") or match.get("title") or "").strip()
            english = str(match.get("title_english") or "").strip()
            if ukrainian:
                item["title"] = ukrainian
                item["title_ukrainian"] = ukrainian
            if english:
                item["title_english"] = english
            url = str(match.get("url") or "").strip()
            if url.startswith("https://mikai.me/"):
                item["url"] = url
        filled.append(item)
    return filled
