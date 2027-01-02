"""Mikai public anime lookup. Ukrainian titles, metadata, and dub releases.

Public catalog reads need no API key. An optional key only raises the
per-minute limit. Every request names this client in User-Agent.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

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

_LINK_ASK = re.compile(
    r"(?:"
    r"дай\s+посилан\w*|скинь\s+посилан\w*|надішли\s+посилан\w*|"
    r"give(?:\s+me)?\s+(?:the\s+)?link|send(?:\s+me)?\s+(?:the\s+)?link|"
    r"^\s*(?:юко|yuko)?\s*[,:]?\s*(?:посилання|лінк|link)\s*[.!?]*\s*$"
    r")",
    re.IGNORECASE,
)
_LATEST_RELEASES = re.compile(
    r"(?:"
    r"останн\w*\s+реліз\w*|нові\s+реліз\w*|latest\s+releases?|"
    r"newest\s+releases?|recent\s+releases?"
    r")",
    re.IGNORECASE,
)
_UKRAINIAN_DUB = re.compile(
    r"(?:"
    r"українськ\w*\s+озвуч\w*|українською\s+озвуч\w*|"
    r"ukrainian\s+dub(?:bing|bed)?"
    r")",
    re.IGNORECASE,
)
_ANIME_WHATS_NEW = re.compile(
    r"(?:"
    r"що\s+(?:там\s+)?нового\s+в\s+аніме|"
    r"what(?:'s|\s+is)\s+new\s+in\s+anime|"
    r"новини\s+аніме|аніме\s+новини|anime\s+news"
    r")",
    re.IGNORECASE,
)
_NEWS_MELVOICE_SHOW = 5
_TEAM_WORKS_ASK = re.compile(
    r"(?:"
    r"озвучив|озвучила|озвучує|озвучують|роботи|тайтли|"
    r"скільки\s+серій|прогрес|dubbed|works?"
    r")",
    re.IGNORECASE,
)
_BOT_NAME = re.compile(
    r"@?\b(?:yuko|юко|yoko|youko|юка|йоко)(?:_bot)?\b",
    re.IGNORECASE,
)
_MIKAI_URL = re.compile(r"https://mikai\.me/[^\s)>\]\"']+")
_UPDATE_PAGE_LIMIT = 100
_UPDATE_PAGE_CAP = 10
_TEAM_CATALOG_LIMIT = 100
_TEAM_CATALOG_PAGE_CAP = 10
_TEAM_WORK_SHOW = 5
_PLAYER_CONCURRENCY = 8
_OSLO = ZoneInfo("Europe/Oslo")
_EN_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
_UK_MONTHS = (
    "січня",
    "лютого",
    "березня",
    "квітня",
    "травня",
    "червня",
    "липня",
    "серпня",
    "вересня",
    "жовтня",
    "листопада",
    "грудня",
)
_EN_MONTHS_LONG = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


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


def _parse_added_at(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def format_added_date(value: Any, language: str) -> str:
    """Show a Mikai first-added timestamp as a calendar date in Europe/Oslo."""
    stamp = value if isinstance(value, datetime) else _parse_added_at(value)
    if stamp is None:
        return ""
    local = stamp.astimezone(_OSLO)
    if (language or "uk").strip().lower() == "en":
        return f"{local.day} {_EN_MONTHS[local.month - 1]} {local.year}"
    return f"{local.day:02d}.{local.month:02d}.{local.year}"


def format_release_day(value: Any, language: str) -> str:
    """Show a release date as a day and month, adding the year after 365 days."""
    stamp = value if isinstance(value, datetime) else _parse_added_at(value)
    if stamp is None:
        return ""
    local = stamp.astimezone(_OSLO)
    recent = datetime.now(timezone.utc) - local.astimezone(timezone.utc) <= timedelta(days=365)
    if (language or "uk").strip().lower() == "en":
        day = f"{local.day} {_EN_MONTHS_LONG[local.month - 1]}"
    else:
        day = f"{local.day} {_UK_MONTHS[local.month - 1]}"
    if recent:
        return day
    return f"{day} {local.year}"


def title_page_url(ids: Any) -> str:
    """Public Mikai page for a title. The site wants ``{id}-{slug}``."""
    if not isinstance(ids, dict):
        return ""
    mikai_id = ids.get("mikai")
    if mikai_id in (None, ""):
        return ""
    slug = str(ids.get("slug") or "").strip()
    if slug:
        return f"https://mikai.me/anime/{mikai_id}-{slug}"
    return ""


def looks_like_link_ask(text: str) -> bool:
    return bool(_LINK_ASK.search(text or ""))


def looks_like_latest_releases_ask(text: str) -> bool:
    return bool(_LATEST_RELEASES.search(text or ""))


def looks_like_ukrainian_dub_ask(text: str) -> bool:
    return bool(_UKRAINIAN_DUB.search(text or ""))


def looks_like_anime_whats_new_ask(text: str) -> bool:
    return bool(_ANIME_WHATS_NEW.search(text or ""))


def looks_like_team_works_ask(text: str) -> bool:
    return bool(_TEAM_WORKS_ASK.search(text or ""))


def looks_like_anime_follow_up(text: str) -> bool:
    cleaned = _BOT_NAME.sub(" ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ?!.,")
    if not cleaned:
        return False
    if looks_like_ukrainian_dub_ask(cleaned) or looks_like_latest_releases_ask(cleaned):
        return True
    words = cleaned.split()
    return len(words) <= 6 and (
        cleaned.casefold().startswith(("а ", "and "))
        or len(words) <= 3
    )


def primary_team_only(text: str, aliases: tuple[str, ...] = DEFAULT_PRIMARY_TEAM_ALIASES) -> bool:
    cleaned = _BOT_NAME.sub(" ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ?!.,")
    if not cleaned:
        return False
    folded = cleaned.casefold()
    return any(folded == alias.casefold() for alias in aliases if alias)


def mikai_urls_in(text: str) -> list[str]:
    found: list[str] = []
    for raw in _MIKAI_URL.findall(text or ""):
        url = raw.rstrip(".,;:!?\"'")
        if url not in found:
            found.append(url)
    return found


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


def _english(language: str) -> bool:
    return (language or "uk").strip().lower() == "en"


def uk_plural(count: Any, one: str, few: str, many: str) -> str:
    try:
        number = abs(int(count))
    except (TypeError, ValueError):
        return many
    if number % 10 == 1 and number % 100 != 11:
        return one
    if 2 <= number % 10 <= 4 and not (12 <= number % 100 <= 14):
        return few
    return many


def _episode_noun(count: Any, language: str) -> str:
    if _english(language):
        try:
            return "episode" if abs(int(count)) == 1 else "episodes"
        except (TypeError, ValueError):
            return "episodes"
    return uk_plural(count, "серія", "серії", "серій")


def _title_noun(count: Any, language: str) -> str:
    if _english(language):
        try:
            return "title" if abs(int(count)) == 1 else "titles"
        except (TypeError, ValueError):
            return "titles"
    return uk_plural(count, "тайтл", "тайтли", "тайтлів")


def _team_names(release: dict[str, Any], language: str = "en") -> str:
    names = [
        str(team.get("name") or "").strip()
        for team in release.get("teams") or []
        if isinstance(team, dict) and str(team.get("name") or "").strip()
    ]
    if names:
        return ", ".join(names)
    return "unknown team" if _english(language) else "невідома команда"


def _release_kind(release: dict[str, Any], language: str) -> str:
    kind = "dub" if release.get("kind") == "voice" else "subtitles"
    if release.get("kind") not in {"voice", "sub"}:
        kind = str(release.get("kind") or "release")
    if _english(language):
        return kind
    if kind == "dub":
        return "озвучення"
    if kind == "subtitles":
        return "субтитри"
    return kind


def release_line(release: dict[str, Any], *, total: Any = None, language: str = "en") -> str:
    kind = _release_kind(release, language)
    count = release.get("episodesCount")
    last = release.get("lastEpisode")
    english = _english(language)
    if count is not None:
        progress = f"{count} {_episode_noun(count, language)}"
    else:
        progress = "episode count unknown" if english else "кількість серій невідома"
    if last is not None:
        progress += f", last episode {last}" if english else f", остання серія {last}"
    if total not in (None, "", 0, "0"):
        progress += f" of {total}" if english else f" з {total}"
    return f"{_team_names(release, language)} ({kind}): {progress}"


def localize_release_progress(progress: str, language: str) -> str:
    """Rewrite a stored English progress line for the reply language."""
    text = str(progress or "").strip()
    if not text or _english(language):
        return text
    text = text.replace("unknown team", "невідома команда")
    text = text.replace("(dub)", "(озвучення)")
    text = text.replace("(subtitles)", "(субтитри)")
    text = text.replace("episode count unknown", "кількість серій невідома")
    text = re.sub(
        r"(\d+) episodes?",
        lambda match: f"{match.group(1)} {_episode_noun(match.group(1), language)}",
        text,
    )
    text = re.sub(r"last episode (\d+)", r"остання серія \1", text)
    text = re.sub(r" of (\d+)", r" з \1", text)
    missing = re.fullmatch(r"(.+) has no release listed for this title\.", text)
    if missing:
        return f"{missing.group(1)} не має релізу для цього тайтлу."
    return text


def localize_poster_credit(credit: str, language: str) -> str:
    text = str(credit or "").strip()
    if text.startswith("Poster: ") and not _english(language):
        return "Постер: " + text[len("Poster: ") :]
    return text


def localize_license_note(note: str, language: str) -> str:
    text = str(note or "").strip()
    if not text or _english(language):
        return text
    held = re.fullmatch(r"Licensed in Ukraine by (.+)\.", text)
    if held:
        return f"Ліцензовано в Україні: {held.group(1)}."
    if text == "Licensed in Ukraine.":
        return "Ліцензовано в Україні."
    return text


_STATUS_UK = {
    "Finished Airing": "Завершено",
    "Currently Airing": "Зараз виходить",
    "Not yet aired": "Ще не виходило",
    "Cancelled": "Скасовано",
    "Hiatus": "Пауза",
}


def localize_status(status: Any, language: str) -> str:
    text = str(status or "").strip()
    if not text or _english(language):
        return text
    return _STATUS_UK.get(text, text)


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
    primary_episode_counts = [
        row.get("episodesCount")
        for row in primary_rows
        if row.get("episodesCount") is not None
    ]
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
    url = str(item.get("url") or "").strip() or title_page_url(ids)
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
        "primary_episode_counts": primary_episode_counts,
        "poster_credit": poster_credit,
        "license_note": license_note,
        "episodes_total": total,
        "title_ukrainian": str(titles.get("ua") or "").strip(),
        "title_original": str(titles.get("original") or "").strip(),
        "slug": str(ids.get("slug") or "").strip(),
    }


def format_anime_evidence(show: dict[str, Any], language: str = "en") -> str:
    """Extra live lines for a catalog hit. Empty when the provider sent none."""
    lines: list[str] = []
    english_title = str(show.get("title_english") or "").strip()
    title = str(show.get("title") or "").strip()
    if english_title and english_title != title:
        lines.append(f"English title: {english_title}")
    progress = localize_release_progress(
        str(show.get("primary_team_progress") or "").strip(), language
    )
    if progress:
        lines.append(f"Primary team: {progress}")
    dubbing = show.get("dubbing") or []
    if isinstance(dubbing, list) and dubbing:
        lines.append("Ukrainian releases:")
        lines.extend(
            f"• {localize_release_progress(str(row), language)}"
            for row in dubbing
            if str(row).strip()
        )
    credit = localize_poster_credit(str(show.get("poster_credit") or "").strip(), language)
    if credit:
        lines.append(credit)
    license_note = localize_license_note(str(show.get("license_note") or "").strip(), language)
    if license_note:
        lines.append(license_note)
    url = str(show.get("url") or "").strip()
    if url:
        lines.append(f"Mikai: {url}")
    ukrainian = str(show.get("title_ukrainian") or show.get("title") or "").strip()
    if ukrainian:
        lines.append(
            "In Ukrainian, lead with this Ukrainian title: "
            f"{ukrainian}. The English title may follow it."
        )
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
        self._team_releases: list[dict[str, Any]] | None = None
        self._team_releases_at: datetime | None = None
        self._team_works: list[dict[str, Any]] | None = None
        self._team_works_at: datetime | None = None
        self._voice_updates: list[dict[str, Any]] | None = None
        self._voice_updates_at: datetime | None = None
        self._voice_updates_complete = False
        self._introduced = False

    @property
    def primary_team_name(self) -> str:
        return self._primary_team_name

    def mentions_primary_team(self, text: str) -> bool:
        haystack = (text or "").casefold()
        if not haystack:
            return False
        return any(alias.casefold() in haystack for alias in self._aliases)

    def is_primary_team_only(self, text: str) -> bool:
        return primary_team_only(text, self._aliases)

    def catalog_query(self, query: str) -> str:
        """Drop the primary team name so a title search still hits Mikai."""
        text = query or ""
        for alias in sorted(self._aliases, key=len, reverse=True):
            text = re.sub(re.escape(alias), " ", text, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s+", " ", text).strip(" -—,.")
        return cleaned or (query or "").strip()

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
        needle = self.catalog_query(query)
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
            return await self._with_scores(self._airing[:limit])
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
            return await self._with_scores(self._airing[:limit]) if self._airing else []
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
        return await self._with_scores(shows[:limit])

    async def primary_team_context(self, title_query: str | None = None) -> str | None:
        """Team card plus recent and unfinished works. A named title adds progress."""
        snapshot = await self.team_works_snapshot(title_query)
        if snapshot is None:
            return None
        return format_team_works_context(snapshot)

    async def team_works_snapshot(self, title_query: str | None = None) -> dict[str, Any] | None:
        team = await self._get(f"/teams/{self._primary_team_id}", None, "team")
        card = team.get("result") if isinstance(team, dict) else None
        if not isinstance(card, dict):
            return None
        works = await self._team_works_by_added()
        recent = works[:_TEAM_WORK_SHOW]
        unfinished = [item for item in works if item.get("unfinished")][:_TEAM_WORK_SHOW]
        named = None
        needle = self.catalog_query(title_query or "")
        if needle and not self.mentions_primary_team(needle):
            hit = await self.search(needle)
            if hit:
                named = self._team_work_item(hit)
                player = await self._player(hit.get("mikai_id"))
                added = self._newest_team_added(player)
                if added:
                    named["added_at"] = added
        slug = str(card.get("slug") or "").strip()
        team_url = f"https://mikai.me/team/{slug}" if slug else ""
        if not team_url and self._primary_team_id == DEFAULT_PRIMARY_TEAM_ID:
            team_url = "https://mikai.me/team/melvoice"
        return {
            "name": str(card.get("name") or self._primary_team_name),
            "anime_count": card.get("animeCount"),
            "has_voice": card.get("hasVoice") is True,
            "has_subs": card.get("hasSubs") is True,
            "team_url": team_url,
            "recent": recent,
            "unfinished": unfinished,
            "named": named,
        }

    async def latest_team_releases(self, limit: int = 8) -> list[dict[str, Any]]:
        """Newest Melvoice title by the date its newest episode was first added."""
        now = datetime.now()
        if (
            self._team_releases is not None
            and self._team_releases_at is not None
            and now - self._team_releases_at < timedelta(seconds=_CACHE_TTL_SECONDS)
        ):
            return _newest_release_per_title(self._team_releases)[:limit]
        episodes, complete = await self._team_episodes_by_added()
        if episodes and complete:
            self._team_releases = episodes
            self._team_releases_at = now
            return _newest_release_per_title(episodes)[:limit]
        if episodes:
            return _newest_release_per_title(episodes)[:limit]
        if self._team_releases:
            return _newest_release_per_title(self._team_releases)[:limit]
        return []

    async def latest_ukrainian_releases(self, limit: int = 8) -> list[dict[str, Any]]:
        """Newest Ukrainian dub title from ``/updates``, one entry per title."""
        return await self._latest_updates(limit=limit)

    async def _latest_updates(self, *, limit: int) -> list[dict[str, Any]]:
        needed = max(limit, 8)
        now = datetime.now()
        cached = self._voice_updates
        cached_at = self._voice_updates_at
        if (
            cached is not None
            and cached_at is not None
            and now - cached_at < timedelta(seconds=_AIRING_CACHE_TTL_SECONDS)
        ):
            grouped = _newest_release_per_title(cached)
            if len(grouped) >= needed or self._voice_updates_complete:
                return grouped[:limit]
        found: list[dict[str, Any]] = []
        seen: set[tuple[Any, Any, Any]] = set()
        complete = False
        for page in range(1, _UPDATE_PAGE_CAP + 1):
            data = await self._get(
                "/updates",
                {"limit": _UPDATE_PAGE_LIMIT, "page": page, "order": "desc"},
                "updates",
            )
            if not isinstance(data, dict):
                grouped = _newest_release_per_title(found)
                if grouped:
                    return grouped[:limit]
                return _newest_release_per_title(cached)[:limit] if cached else []
            rows = data.get("result")
            if not isinstance(rows, list) or not rows:
                complete = True
                break
            for row in rows:
                if not isinstance(row, dict):
                    continue
                if row.get("kind") != "voice":
                    continue
                anime = row.get("anime") if isinstance(row.get("anime"), dict) else {}
                ids = anime.get("ids") if isinstance(anime.get("ids"), dict) else {}
                titles = anime.get("titles") if isinstance(anime.get("titles"), dict) else {}
                title = (
                    str(titles.get("ua") or "").strip()
                    or str(titles.get("english") or "").strip()
                )
                key = (ids.get("mikai"), row.get("kind"), row.get("episode"))
                if not title or key in seen:
                    continue
                seen.add(key)
                teams = row.get("teams") if isinstance(row.get("teams"), list) else []
                team_name = ""
                if teams and isinstance(teams[0], dict):
                    team_name = str(teams[0].get("name") or "").strip()
                found.append(
                    {
                        "title": title,
                        "title_ukrainian": str(titles.get("ua") or "").strip(),
                        "kind": "dub",
                        "episode": row.get("episode"),
                        "published_at": row.get("publishedAt"),
                        "added_at": row.get("publishedAt"),
                        "url": title_page_url(ids),
                        "team": team_name,
                    }
                )
                if len(_newest_release_per_title(found)) >= needed:
                    break
            if len(_newest_release_per_title(found)) >= needed:
                break
            if len(rows) < _UPDATE_PAGE_LIMIT:
                complete = True
                break
        else:
            complete = True
        self._voice_updates = found
        self._voice_updates_at = now
        self._voice_updates_complete = complete
        return _newest_release_per_title(found)[:limit]

    async def _team_works_by_added(self) -> list[dict[str, Any]]:
        now = datetime.now()
        if (
            self._team_works is not None
            and self._team_works_at is not None
            and now - self._team_works_at < timedelta(seconds=_CACHE_TTL_SECONDS)
        ):
            return self._team_works
        catalog = await self._all_team_catalog()
        players = await self._players_for(catalog)
        works: list[dict[str, Any]] = []
        complete = bool(catalog) and all(player is not None for _row, player in players)
        for row, player in players:
            item = self._team_work_from_player(row, player)
            if item is None:
                continue
            works.append(item)
        works.sort(key=lambda item: str(item.get("added_at") or ""), reverse=True)
        if works and complete:
            self._team_works = works
            self._team_works_at = now
            return works
        if works:
            return works
        return self._team_works or []

    async def _team_episodes_by_added(self) -> tuple[list[dict[str, Any]], bool]:
        catalog = await self._all_team_catalog()
        players = await self._players_for(catalog)
        complete = bool(catalog) and all(player is not None for _row, player in players)
        found: list[dict[str, Any]] = []
        seen: set[tuple[Any, Any, Any]] = set()
        for row, player in players:
            ids = row.get("ids") if isinstance(row.get("ids"), dict) else {}
            titles = row.get("titles") if isinstance(row.get("titles"), dict) else {}
            title = (
                str(titles.get("ua") or "").strip()
                or str(titles.get("english") or "").strip()
            )
            if not title:
                continue
            for release in self._team_player_releases(player):
                kind_raw = release.get("kind")
                kind = "dub" if kind_raw == "voice" else "subtitles"
                if kind_raw not in {"voice", "sub"}:
                    kind = str(kind_raw or "release")
                for episode in release.get("episodes") or []:
                    if not isinstance(episode, dict):
                        continue
                    added = str(episode.get("addedAt") or "").strip()
                    if not added:
                        continue
                    number = episode.get("number")
                    if number is None:
                        number = episode.get("label")
                    key = (ids.get("mikai"), kind_raw, number)
                    if key in seen:
                        continue
                    seen.add(key)
                    found.append(
                        {
                            "title": title,
                            "title_ukrainian": str(titles.get("ua") or "").strip(),
                            "title_english": str(titles.get("english") or "").strip(),
                            "kind": kind,
                            "episode": number,
                            "added_at": added,
                            "url": title_page_url(ids),
                            "team": self._primary_team_name,
                        }
                    )
        found.sort(key=_episode_added_key, reverse=True)
        return found, complete

    async def _all_team_catalog(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[Any] = set()
        for page in range(1, _TEAM_CATALOG_PAGE_CAP + 1):
            data = await self._get(
                "/anime",
                {
                    "teams": self._primary_team_id,
                    "sort": "updated",
                    "order": "desc",
                    "limit": _TEAM_CATALOG_LIMIT,
                    "page": page,
                },
                "team_catalog",
            )
            batch = data.get("result") if isinstance(data, dict) else None
            if not isinstance(batch, list) or not batch:
                break
            for row in batch:
                if not isinstance(row, dict):
                    continue
                ids = row.get("ids") if isinstance(row.get("ids"), dict) else {}
                mikai_id = ids.get("mikai")
                if mikai_id in seen:
                    continue
                seen.add(mikai_id)
                rows.append(row)
            pages = 1
            if isinstance(data, dict):
                try:
                    pages = int(data.get("pages") or 1)
                except (TypeError, ValueError):
                    pages = 1
            if page >= pages:
                break
        return rows

    async def _players_for(
        self, rows: list[dict[str, Any]]
    ) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        gate = asyncio.Semaphore(_PLAYER_CONCURRENCY)

        async def one(row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
            ids = row.get("ids") if isinstance(row.get("ids"), dict) else {}
            async with gate:
                player = await self._player(ids.get("mikai"))
            return row, player

        if not rows:
            return []
        return list(await asyncio.gather(*(one(row) for row in rows)))

    async def _player(self, mikai_id: Any) -> dict[str, Any] | None:
        if mikai_id in (None, ""):
            return None
        data = await self._get(f"/anime/{mikai_id}/player", None, "player")
        item = data.get("result") if isinstance(data, dict) else None
        return item if isinstance(item, dict) else None

    def _team_player_releases(self, player: dict[str, Any] | None) -> list[dict[str, Any]]:
        if not isinstance(player, dict):
            return []
        releases = player.get("releases")
        if not isinstance(releases, list):
            return []
        return [
            row
            for row in releases
            if isinstance(row, dict) and self._primary_team_id in _team_ids(row)
        ]

    def _newest_team_added(self, player: dict[str, Any] | None) -> str:
        newest = ""
        for release in self._team_player_releases(player):
            for episode in release.get("episodes") or []:
                if not isinstance(episode, dict):
                    continue
                added = str(episode.get("addedAt") or "").strip()
                if added and added > newest:
                    newest = added
        return newest

    def _team_work_from_player(
        self, row: dict[str, Any], player: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        releases = self._team_player_releases(player)
        if not releases:
            return None
        show = show_from_mikai(
            {
                **row,
                "releases": releases,
                "episodes": row.get("episodes"),
            },
            synopsis_limit=120,
            primary_team_id=self._primary_team_id,
            primary_team_name=self._primary_team_name,
        )
        item = self._team_work_item(show)
        item["added_at"] = self._newest_team_added(player)
        if not item["added_at"]:
            return None
        return item

    def _team_work_item(self, show: dict[str, Any]) -> dict[str, Any]:
        progress = str(show.get("primary_team_progress") or "").strip()
        total = show.get("episodes_total")
        unfinished = False
        stored_counts = show.get("primary_episode_counts")
        counts: list[int] = []
        if isinstance(stored_counts, list):
            for value in stored_counts:
                try:
                    counts.append(int(value))
                except (TypeError, ValueError):
                    continue
        if not counts and progress:
            counts = [int(value) for value in re.findall(r"(\d+) episodes", progress)]
        if counts and total not in (None, "", 0, "0"):
            try:
                total_n = int(total)
            except (TypeError, ValueError):
                total_n = 0
            if total_n and any(count < total_n for count in counts):
                unfinished = True
        return {
            "id": show.get("mikai_id"),
            "title": str(show.get("title") or "").strip(),
            "title_ukrainian": str(show.get("title_ukrainian") or show.get("title") or "").strip(),
            "title_english": str(show.get("title_english") or "").strip(),
            "status": str(show.get("status") or "").strip(),
            "progress": progress,
            "url": str(show.get("url") or "").strip(),
            "unfinished": unfinished,
            "added_at": str(show.get("added_at") or "").strip(),
        }

    async def _with_scores(self, shows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        filled: list[dict[str, Any]] = []
        for show in shows:
            current = dict(show)
            if current.get("score") in (None, "", "N/A") and current.get("mikai_id"):
                detail = await self._detail(current.get("mikai_id"))
                if detail:
                    if detail.get("score") not in (None, "", "N/A"):
                        current["score"] = detail.get("score")
                    if detail.get("url") and not current.get("url"):
                        current["url"] = detail.get("url")
            filled.append(current)
        return filled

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


def _episode_added_key(item: dict[str, Any]) -> tuple[str, int]:
    try:
        number = int(item.get("episode") or 0)
    except (TypeError, ValueError):
        number = 0
    return str(item.get("added_at") or ""), number


def _newest_release_per_title(episodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep each title's newest first-added episode, in the existing addedAt order."""
    grouped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in episodes:
        key = str(row.get("url") or row.get("title") or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        grouped.append(row)
    return grouped


def _display_title(item: dict[str, Any], language: str) -> str:
    ukrainian = str(item.get("title_ukrainian") or item.get("title") or "").strip()
    english = str(item.get("title_english") or "").strip()
    if (language or "uk").strip().lower() == "en":
        return english or ukrainian
    return ukrainian or english


def _work_line(item: dict[str, Any], language: str) -> str:
    title = _display_title(item, language)
    progress = localize_release_progress(str(item.get("progress") or "").strip(), language)
    added = format_added_date(item.get("added_at"), language)
    url = str(item.get("url") or "").strip()
    bits = [title]
    if progress:
        bits.append(progress)
    if added:
        bits.append(added)
    line = " — ".join(bit for bit in bits if bit)
    if url:
        line = f"{line}\n{url}"
    return line


def format_team_works_context(snapshot: dict[str, Any]) -> str:
    name = str(snapshot.get("name") or "Melvoice")
    lines = [
        f"[Live dubbing team data from mikai, {name}:]",
        f"{name} is the primary team (also called Melodic Voice).",
        f"Titles on Mikai: {snapshot.get('anime_count')}.",
    ]
    if snapshot.get("team_url"):
        lines.append(f"Team page: {snapshot['team_url']}")
    named = snapshot.get("named")
    if isinstance(named, dict) and named.get("title"):
        lines.append(f"Title: {named.get('title')}")
        if named.get("progress"):
            lines.append(str(named["progress"]))
        added = format_added_date(named.get("added_at"), "uk")
        if added:
            lines.append(f"First added: {added}")
        if named.get("url"):
            lines.append(str(named["url"]))
    if snapshot.get("unfinished"):
        lines.append("Unfinished dubs:")
        for item in snapshot["unfinished"]:
            lines.append("• " + _work_line(item, "uk").replace("\n", " "))
    if snapshot.get("recent"):
        lines.append("Newest by first-added episode:")
        for item in snapshot["recent"]:
            lines.append("• " + _work_line(item, "uk").replace("\n", " "))
    lines.append("Source: Mikai. Name the team when you mention its releases.")
    lines.append("Keep every Mikai link intact.")
    return "\n".join(lines)


def format_team_works_reply(snapshot: dict[str, Any], language: str) -> str:
    english = (language or "uk").strip().lower() == "en"
    name = str(snapshot.get("name") or "Melvoice")
    lines: list[str] = []
    named = snapshot.get("named")
    if isinstance(named, dict) and named.get("title"):
        title = _display_title(named, language)
        if english:
            lines.append(f"{name} on {title}:")
        else:
            lines.append(f"{name} у «{title}»:")
        if named.get("progress"):
            lines.append(localize_release_progress(str(named["progress"]), language))
        added = format_added_date(named.get("added_at"), language)
        if added:
            lines.append(added)
        if named.get("url"):
            lines.append(str(named["url"]))
        return "\n".join(lines)
    count = snapshot.get("anime_count")
    noun = _title_noun(count, language)
    if english:
        lines.append(f"{name} (Melodic Voice), {count} {noun} on Mikai.")
    else:
        lines.append(f"{name} (Melodic Voice), на Mikai {count} {noun}.")
    unfinished = snapshot.get("unfinished") or []
    recent = snapshot.get("recent") or []
    if unfinished:
        lines.append("Ще в роботі:" if not english else "Still in progress:")
        for item in unfinished:
            lines.append(_work_line(item, language))
    if recent:
        lines.append(
            "Newest by first added:" if english else "Найновіші за першим додаванням:"
        )
        for item in recent:
            lines.append(_work_line(item, language))
    if snapshot.get("team_url"):
        lines.append(str(snapshot["team_url"]))
    lines.append("Дані: mikai.me" if not english else "Data: mikai.me")
    return "\n".join(lines)


def _channel_url(row: dict[str, Any]) -> str:
    channel = str(row.get("telegram_url") or row.get("video_url") or "").strip()
    if channel.startswith("https://t.me/melvoice/"):
        return channel
    return ""


def _mikai_url(row: dict[str, Any]) -> str:
    url = str(row.get("url") or "").strip()
    if url.startswith("https://mikai.me/"):
        return url
    return ""


def release_list_lines(
    rows: list[dict[str, Any]],
    language: str,
    *,
    show_team: bool = False,
) -> list[dict[str, str]]:
    """Plain fields for one latest-release item. Titles stay unescaped."""
    english = (language or "uk").strip().lower() == "en"
    lines: list[dict[str, str]] = []
    for row in rows:
        kind = str(row.get("kind") or "release")
        mark = "💬" if kind == "subtitles" else "🎙"
        bits: list[str] = []
        episode = row.get("episode")
        if episode not in (None, ""):
            if english:
                bits.append(f"episode {episode}")
            else:
                bits.append(f"{episode} {_episode_noun(episode, language)}")
        if kind == "subtitles":
            bits.append("subtitles" if english else "субтитри")
        elif kind not in {"dub", "release", ""}:
            bits.append(kind)
        team = str(row.get("team") or "").strip()
        if show_team and team:
            bits.append(team)
        added = format_release_day(row.get("added_at"), language)
        if added:
            bits.append(added)
        channel = _channel_url(row)
        video = str(row.get("video_url") or "").strip()
        if not video.startswith("https://peertube.in.ua/"):
            video = ""
        meta = mark if not bits else f"{mark} " + " · ".join(bits)
        lines.append(
            {
                "title": _display_title(row, language),
                "url": _mikai_url(row),
                "meta": meta,
                "watch_label": (
                    ("Watch in Telegram" if english else "Дивитися в Telegram")
                    if channel
                    else ""
                ),
                "watch_url": channel,
                "video_label": ("Watch video" if english else "Дивитися відео") if video else "",
                "video_url": video,
            }
        )
    return lines


def _html_title(title: str, url: str) -> str:
    label = html.escape(title or "", quote=False)
    if url:
        href = html.escape(url, quote=True)
        return f'<a href="{href}">{label}</a>'
    return label


def looks_like_release_list_html(text: str) -> bool:
    """True when a reply already carries a formatted latest-release list."""
    body = text or ""
    return (
        "<b>Останні релізи Melodic Voice</b>" in body
        or "<b>Latest Melodic Voice releases</b>" in body
        or "<b>Останні релізи української озвучки</b>" in body
        or "<b>Latest Ukrainian dub releases</b>" in body
    )


def format_latest_releases_reply(
    rows: list[dict[str, Any]],
    language: str,
    *,
    heading: str | None = None,
    empty: str | None = None,
    show_team: bool = False,
) -> str:
    english = (language or "uk").strip().lower() == "en"
    if not rows:
        if empty:
            return empty
        return (
            "Mikai has no recent Melvoice releases right now."
            if english
            else "Зараз на Mikai немає свіжих релізів Melvoice."
        )
    title = heading or (
        "Latest Melodic Voice releases" if english else "Останні релізи Melodic Voice"
    )
    parts = [f"<b>{html.escape(title, quote=False)}</b>"]
    for item in release_list_lines(rows, language, show_team=show_team):
        meta = html.escape(item["meta"], quote=False)
        if item["watch_url"]:
            href = html.escape(item["watch_url"], quote=True)
            label = html.escape(item["watch_label"], quote=False)
            meta = f'{meta} · <a href="{href}">{label}</a>'
        if item["video_url"]:
            href = html.escape(item["video_url"], quote=True)
            label = html.escape(item["video_label"], quote=False)
            meta = f'{meta} · <a href="{href}">{label}</a>'
        parts.append(f"{_html_title(item['title'], item['url'])}\n{meta}")
    credit = "Data: mikai.me" if english else "Дані: mikai.me"
    parts.append(f"<i>{credit}</i>")
    return "\n\n".join(parts)


def format_ukrainian_releases_reply(rows: list[dict[str, Any]], language: str) -> str:
    english = (language or "uk").strip().lower() == "en"
    return format_latest_releases_reply(
        rows,
        language,
        heading=(
            "Latest Ukrainian dub releases"
            if english
            else "Останні релізи української озвучки"
        ),
        empty=(
            "Mikai has no recent Ukrainian dub releases right now."
            if english
            else "Зараз на Mikai немає свіжих релізів української озвучки."
        ),
        show_team=True,
    )


def format_melvoice_news_block(rows: list[dict[str, Any]], language: str) -> str:
    if not rows:
        return ""
    english = (language or "uk").strip().lower() == "en"
    block = format_latest_releases_reply(
        rows[:_NEWS_MELVOICE_SHOW],
        language,
        heading=(
            "Latest Melodic Voice releases"
            if english
            else "Останні релізи Melodic Voice"
        ),
    )
    return block


def format_airing_reply(
    shows: list[dict[str, Any]],
    language: str,
    releases: list[dict[str, Any]] | None = None,
) -> str:
    english = (language or "uk").strip().lower() == "en"
    lines: list[str] = []
    if shows:
        lines.append(
            "What's new in anime right now:"
            if english
            else "Що зараз нового в аніме:"
        )
        for show in shows:
            title = _display_title(show, language)
            lines.append(_html_title(title, _mikai_url(show)))
        if not releases:
            credit = "Data: mikai.me" if english else "Дані: mikai.me"
            lines.append(f"<i>{credit}</i>")
    elif not releases:
        return (
            "Mikai has no fresh airing data right now."
            if english
            else "Зараз на Mikai немає свіжих даних про те, що виходить."
        )
    block = format_melvoice_news_block(list(releases or []), language)
    if block:
        if lines:
            lines.append("")
        lines.append(block)
    return "\n".join(lines)


def format_link_reply(url: str, title: str, language: str) -> str:
    english = (language or "uk").strip().lower() == "en"
    label = title.strip() or ("Mikai" if english else "Mikai")
    if english:
        return f"{label}: {url}"
    return f"{label}: {url}"
