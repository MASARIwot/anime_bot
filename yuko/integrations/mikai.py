"""Mikai public anime lookup. Ukrainian titles, metadata, and dub releases.

Public catalog reads need no API key. An optional key only raises the
per-minute limit. Every request names this client in User-Agent.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

logger = logging.getLogger(__name__)

DEFAULT_MIKAI_URL = "https://api.mikai.me/public/v1"
MIKAI_USER_AGENT = "Yuko/1.0 (+https://github.com/MASARIwot/anime_bot)"
# Melvoice is the catalog name of the team also called Melodic Voice.
DEFAULT_PRIMARY_TEAM_ID = 30
DEFAULT_PRIMARY_TEAM_NAME = "Melvoice"
DEFAULT_PRIMARY_TEAM_ALIASES = (
    "Melvoice",
    "Melodic Voice",
    "MelodicVoice",
    "Мелвойс",
    "Мелодік Войс",
)

_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.35
_MAX_RETRY_AFTER_SECONDS = 2.0
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=2.5, sock_read=4)
_INTRODUCE_TIMEOUT = aiohttp.ClientTimeout(total=3, connect=2, sock_read=2)
_CACHE_TTL_SECONDS = 300
_AIRING_CACHE_TTL_SECONDS = 60
_AIRING_FETCH_LIMIT = 20
_TEAM_PROGRESS_TITLES = 3
_RELEASE_LINES = 6

_STATUS_MAP = {
    "finished": "Finished Airing",
    "ongoing": "Currently Airing",
    "announce": "Not yet aired",
    "cancelled": "Cancelled",
    "break": "Hiatus",
}


def _strip_html(text: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", "", value)
    return html.unescape(value).strip()


def _image_url(images: Any) -> str | None:
    if not isinstance(images, dict):
        return None
    poster = images.get("poster") if isinstance(images.get("poster"), dict) else images
    if not isinstance(poster, dict):
        return None
    for size in ("big", "medium", "small"):
        block = poster.get(size)
        if isinstance(block, dict):
            url = block.get("jpg") or block.get("webp")
            if url:
                return str(url)
    return None


def _score(scores: Any) -> Any:
    if not isinstance(scores, dict):
        return "N/A"
    for key in ("mikai", "mal"):
        value = scores.get(key)
        if value is None:
            continue
        try:
            return round(float(value), 1)
        except (TypeError, ValueError):
            continue
    return "N/A"


def _team_ids(release: dict[str, Any]) -> set[int]:
    ids: set[int] = set()
    for team in release.get("teams") or []:
        if not isinstance(team, dict):
            continue
        try:
            ids.add(int(team.get("id")))
        except (TypeError, ValueError):
            continue
    return ids


def _team_names(release: dict[str, Any]) -> str:
    names = [
        str(team.get("name") or "").strip()
        for team in release.get("teams") or []
        if isinstance(team, dict) and str(team.get("name") or "").strip()
    ]
    return ", ".join(names) or "unknown team"


def release_line(release: dict[str, Any], *, total: Any = None) -> str:
    kind = "dub" if release.get("kind") == "voice" else "subtitles"
    if release.get("kind") not in {"voice", "sub"}:
        kind = str(release.get("kind") or "release")
    count = release.get("episodesCount")
    last = release.get("lastEpisode")
    progress = f"{count} episodes" if count is not None else "episode count unknown"
    if last is not None:
        progress += f", last episode {last}"
    if total not in (None, "", 0, "0"):
        progress += f" of {total}"
    return f"{_team_names(release)} ({kind}): {progress}"


def ordered_releases(
    releases: list[Any], *, primary_team_id: int
) -> list[dict[str, Any]]:
    rows = [row for row in releases if isinstance(row, dict)]
    primary = [row for row in rows if primary_team_id in _team_ids(row)]
    rest = [row for row in rows if primary_team_id not in _team_ids(row)]
    return primary + rest


def show_from_mikai(
    item: dict[str, Any],
    *,
    synopsis_limit: int,
    primary_team_id: int,
    primary_team_name: str,
) -> dict[str, Any]:
    titles = item.get("titles") if isinstance(item.get("titles"), dict) else {}
    title = (
        str(titles.get("ua") or "").strip()
        or str(titles.get("english") or "").strip()
        or str(titles.get("original") or "").strip()
    )
    ids = item.get("ids") if isinstance(item.get("ids"), dict) else {}
    episodes = item.get("episodes")
    total = None
    if isinstance(episodes, dict):
        total = episodes.get("total") or episodes.get("aired")
    elif episodes not in (None, ""):
        total = episodes
    synopsis = _strip_html(str(item.get("description") or ""))
    if len(synopsis) > synopsis_limit:
        synopsis = synopsis[:synopsis_limit].rstrip() + "..."
    status_raw = str(item.get("status") or "")
    releases = ordered_releases(item.get("releases") or [], primary_team_id=primary_team_id)
    dubbing = [release_line(row, total=total) for row in releases[:_RELEASE_LINES]]
    primary_rows = [row for row in releases if primary_team_id in _team_ids(row)]
    if primary_rows:
        primary_progress = "; ".join(release_line(row, total=total) for row in primary_rows)
    elif releases or "releases" in item:
        primary_progress = f"{primary_team_name} has no release listed for this title."
    else:
        primary_progress = ""
    poster_credit = ""
    posters = item.get("uaPosters") or []
    image_url = None
    if isinstance(posters, list) and posters and isinstance(posters[0], dict):
        poster = posters[0]
        image_url = _image_url(poster.get("images"))
        if image_url:
            author = str(poster.get("author") or "").strip()
            team = poster.get("team") if isinstance(poster.get("team"), dict) else {}
            team_name = str(team.get("name") or "").strip()
            credit_bits = [bit for bit in (author, team_name) if bit]
            if credit_bits:
                poster_credit = "Poster: " + ", ".join(credit_bits)
    if not image_url:
        image_url = _image_url(item.get("images"))
    mal_id = ids.get("mal")
    if mal_id is None:
        mal_id = ids.get("mikai")
    url = str(item.get("url") or "").strip()
    license_note = ""
    if item.get("licensed") is True:
        license_block = item.get("license")
        license_note = "Licensed in Ukraine."
        if isinstance(license_block, dict):
            holder = str(license_block.get("holder") or license_block.get("name") or "").strip()
            if holder:
                license_note = f"Licensed in Ukraine by {holder}."
    return {
        "mal_id": mal_id,
        "anilist_id": ids.get("al"),
        "mikai_id": ids.get("mikai"),
        "title": title,
        "title_english": str(titles.get("english") or "").strip(),
        "score": _score(item.get("scores")),
        "status": _STATUS_MAP.get(status_raw, status_raw),
        "synopsis": synopsis,
        "url": url,
        "image_url": image_url,
        "trailer_url": None,
        "source": "mikai",
        "dubbing": dubbing,
        "primary_team_progress": primary_progress,
        "poster_credit": poster_credit,
        "license_note": license_note,
        "episodes_total": total,
    }


def format_anime_evidence(show: dict[str, Any]) -> str:
    """Extra live lines for a catalog hit. Empty when the provider sent none."""
    lines: list[str] = []
    english = str(show.get("title_english") or "").strip()
    title = str(show.get("title") or "").strip()
    if english and english != title:
        lines.append(f"English title: {english}")
    progress = str(show.get("primary_team_progress") or "").strip()
    if progress:
        lines.append(f"Primary team: {progress}")
    dubbing = show.get("dubbing") or []
    if isinstance(dubbing, list) and dubbing:
        lines.append("Ukrainian releases:")
        lines.extend(f"• {row}" for row in dubbing if str(row).strip())
    credit = str(show.get("poster_credit") or "").strip()
    if credit:
        lines.append(credit)
    license_note = str(show.get("license_note") or "").strip()
    if license_note:
        lines.append(license_note)
    if str(show.get("source") or "") == "mikai":
        lines.append("Source: Mikai. Team and poster credit stay with the named authors.")
    return "\n".join(lines)


class MikaiClient:
    """Public Mikai client implementing the AnimeLookup shape."""

    def __init__(
        self,
        *,
        endpoint: str = DEFAULT_MIKAI_URL,
        api_key: str | None = None,
        primary_team_id: int = DEFAULT_PRIMARY_TEAM_ID,
        primary_team_name: str = DEFAULT_PRIMARY_TEAM_NAME,
        primary_team_aliases: tuple[str, ...] = DEFAULT_PRIMARY_TEAM_ALIASES,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._endpoint = (endpoint or DEFAULT_MIKAI_URL).rstrip("/")
        self._api_key = (api_key or "").strip() or None
        self._primary_team_id = int(primary_team_id)
        self._primary_team_name = (primary_team_name or DEFAULT_PRIMARY_TEAM_NAME).strip()
        aliases = [alias.strip() for alias in primary_team_aliases if str(alias).strip()]
        if self._primary_team_name and self._primary_team_name not in aliases:
            aliases.insert(0, self._primary_team_name)
        self._aliases = tuple(aliases)
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._session = session
        self._cache: dict[str, tuple[datetime, str | None, Any]] = {}
        self._airing: list[dict[str, Any]] | None = None
        self._airing_at: datetime | None = None
        self._introduced = False

    @property
    def primary_team_name(self) -> str:
        return self._primary_team_name

    def mentions_primary_team(self, text: str) -> bool:
        haystack = (text or "").casefold()
        if not haystack:
            return False
        return any(alias.casefold() in haystack for alias in self._aliases)

    async def introduce(self) -> None:
        """Tell Mikai which bot is calling. Failure must not stop startup."""
        if self._introduced:
            return
        self._introduced = True
        payload = {
            "name": "Yuko",
            "task": "Looks up anime titles and Ukrainian dub releases for chat replies",
            "usedIn": "https://github.com/MASARIwot/anime_bot",
            "purpose": "Show a person the Ukrainian title card and which team released the dub",
        }
        try:
            await self._request(
                "POST",
                "/client",
                json_body=payload,
                label="client",
                timeout=_INTRODUCE_TIMEOUT,
                cache=False,
            )
        except Exception:
            logger.info("Mikai client introduction skipped")

    async def search(self, query: str) -> dict[str, Any] | None:
        shows = await self.search_many(query, limit=1)
        if not shows:
            return None
        detailed = await self._detail(shows[0].get("mikai_id"))
        return detailed or shows[0]

    async def search_many(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        needle = (query or "").strip()
        if not needle:
            return []
        data = await self._get(
            "/anime",
            {"search": needle, "limit": max(1, min(limit, 8))},
            "search",
        )
        rows = data.get("result") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return []
        return [
            show_from_mikai(
                row,
                synopsis_limit=120,
                primary_team_id=self._primary_team_id,
                primary_team_name=self._primary_team_name,
            )
            for row in rows[:limit]
            if isinstance(row, dict)
        ]

    async def currently_airing(self, limit: int = 8) -> list[dict[str, Any]]:
        now = datetime.now()
        if (
            self._airing is not None
            and self._airing_at is not None
            and now - self._airing_at < timedelta(seconds=_AIRING_CACHE_TTL_SECONDS)
        ):
            return self._airing[:limit]
        data = await self._get(
            "/anime",
            {
                "statuses": "ongoing",
                "sort": "updated",
                "order": "desc",
                "limit": _AIRING_FETCH_LIMIT,
            },
            "airing",
        )
        rows = data.get("result") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return self._airing[:limit] if self._airing else []
        shows = [
            show_from_mikai(
                row,
                synopsis_limit=120,
                primary_team_id=self._primary_team_id,
                primary_team_name=self._primary_team_name,
            )
            for row in rows
            if isinstance(row, dict)
        ]
        self._airing = shows
        self._airing_at = now
        return shows[:limit]

    async def primary_team_context(self, title_query: str | None = None) -> str | None:
        """Team card plus recent works. A named title adds that team's progress."""
        team = await self._get(f"/teams/{self._primary_team_id}", None, "team")
        card = team.get("result") if isinstance(team, dict) else None
        if not isinstance(card, dict):
            return None
        name = str(card.get("name") or self._primary_team_name)
        lines = [
            f"[Live dubbing team data from mikai, {name}:]",
            (
                f"{name} is the primary team"
                + (
                    " (also called Melodic Voice)."
                    if self._primary_team_id == DEFAULT_PRIMARY_TEAM_ID
                    else "."
                )
            ),
            f"Titles on Mikai: {card.get('animeCount')}.",
        ]
        if card.get("hasVoice") is True:
            lines.append("The team publishes Ukrainian dubs.")
        if card.get("hasSubs") is True:
            lines.append("The team publishes Ukrainian subtitles.")
        links = card.get("links") if isinstance(card.get("links"), dict) else {}
        public_links = [
            str(links[key])
            for key in ("telegram", "youtube")
            if str(links.get(key) or "").startswith("https://")
        ]
        if public_links:
            lines.append("Team links: " + ", ".join(public_links))
        works = await self._get(
            f"/teams/{self._primary_team_id}/anime",
            {"limit": 8},
            "team_anime",
        )
        rows = works.get("result") if isinstance(works, dict) else None
        if isinstance(rows, list) and rows:
            lines.append("Recent titles:")
            for row in rows[:8]:
                if not isinstance(row, dict):
                    continue
                titles = row.get("titles") if isinstance(row.get("titles"), dict) else {}
                title = str(titles.get("ua") or titles.get("english") or "").strip()
                if not title:
                    continue
                status = _STATUS_MAP.get(str(row.get("status") or ""), str(row.get("status") or ""))
                episodes = row.get("episodes")
                extra = f", {episodes} episodes" if episodes not in (None, "", 0) else ""
                lines.append(f"• {title} — {status}{extra}")
        needle = (title_query or "").strip()
        if needle and not self.mentions_primary_team(needle):
            hit = await self.search(needle)
            if hit:
                progress = str(hit.get("primary_team_progress") or "").strip()
                lines.append(f"Title: {hit.get('title')}")
                if progress:
                    lines.append(progress)
                total = hit.get("episodes_total")
                if total not in (None, ""):
                    lines.append(f"Title episode total: {total}")
        elif isinstance(rows, list):
            checked = 0
            for row in rows:
                if checked >= _TEAM_PROGRESS_TITLES or not isinstance(row, dict):
                    continue
                ids = row.get("ids") if isinstance(row.get("ids"), dict) else {}
                detail = await self._detail(ids.get("mikai"))
                if not detail:
                    continue
                progress = str(detail.get("primary_team_progress") or "").strip()
                if progress:
                    lines.append(f"{detail.get('title')}: {progress}")
                    checked += 1
        lines.append("Source: Mikai. Name the team when you mention its releases.")
        return "\n".join(lines)

    async def _detail(self, mikai_id: Any) -> dict[str, Any] | None:
        if mikai_id in (None, ""):
            return None
        data = await self._get(
            f"/anime/{mikai_id}",
            {"include": "releases,uaPosters"},
            "detail",
        )
        item = data.get("result") if isinstance(data, dict) else None
        if not isinstance(item, dict):
            return None
        return show_from_mikai(
            item,
            synopsis_limit=200,
            primary_team_id=self._primary_team_id,
            primary_team_name=self._primary_team_name,
        )

    async def _get(
        self, path: str, params: dict[str, Any] | None, label: str
    ) -> dict[str, Any] | None:
        query = f"?{urlencode(params)}" if params else ""
        return await self._request("GET", path + query, label=label, cache=True)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        label: str,
        cache: bool,
        json_body: dict[str, Any] | None = None,
        timeout: aiohttp.ClientTimeout | None = None,
    ) -> dict[str, Any] | None:
        url = self._endpoint + path
        now = datetime.now()
        cached = self._cache.get(url) if cache and method == "GET" else None
        if cached and now - cached[0] < timedelta(seconds=_CACHE_TTL_SECONDS):
            payload = cached[2]
            return payload if isinstance(payload, dict) else None
        headers = {
            "User-Agent": MIKAI_USER_AGENT,
            "Accept": "application/json",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        if cached and cached[1]:
            headers["If-None-Match"] = cached[1]
        request_timeout = timeout or self._timeout
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with session_scope(
                    self._session,
                    timeout=request_timeout,
                    session_cls=aiohttp.ClientSession,
                ) as session:
                    request = session.get if method == "GET" else session.post
                    kwargs: dict[str, Any] = {
                        "headers": headers,
                        **request_timeout_kwargs(self._session, request_timeout),
                    }
                    if json_body is not None:
                        kwargs["json"] = json_body
                    async with request(url, **kwargs) as response:
                        if response.status == 304 and cached:
                            self._cache[url] = (datetime.now(), cached[1], cached[2])
                            payload = cached[2]
                            return payload if isinstance(payload, dict) else None
                        if response.status == 429 and attempt < self._max_attempts:
                            await asyncio.sleep(self._retry_after(response))
                            continue
                        try:
                            data = await response.json(content_type=None)
                        except Exception:
                            data = None
                        if response.status in {200, 201} and isinstance(data, dict) and data.get("ok"):
                            if cache and method == "GET":
                                etag = response.headers.get("ETag") if response.headers else None
                                self._cache[url] = (datetime.now(), etag, data)
                            return data
                        if response.status >= 500 and attempt < self._max_attempts:
                            await asyncio.sleep(self._retry_delay)
                            continue
                        logger.warning("Mikai %s returned %s", label, response.status)
                        return None
            except Exception as exc:
                if attempt < self._max_attempts:
                    logger.info(
                        "Mikai %s error on attempt %s: %s",
                        label,
                        attempt,
                        type(exc).__name__,
                    )
                    await asyncio.sleep(self._retry_delay)
                    continue
                logger.warning("Mikai %s failed: %s", label, type(exc).__name__)
                return None
        return None

    def _retry_after(self, response: Any) -> float:
        raw = ""
        headers = getattr(response, "headers", None) or {}
        try:
            raw = str(headers.get("Retry-After") or "")
        except Exception:
            raw = ""
        try:
            seconds = float(raw)
        except (TypeError, ValueError):
            seconds = self._retry_delay
        return max(0.0, min(seconds, _MAX_RETRY_AFTER_SECONDS))
