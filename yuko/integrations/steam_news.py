"""Official Steam store news via per-app RSS. No API key.

Live source (official posts only):
``GET /feeds/news/app/{appid}/?l=ukrainian&cc=UA`` for Ukrainian chats,
``l=english`` otherwise.

Do not use unfiltered ``ISteamNews/GetNewsForApp`` or the global ``/feeds/news/``
board: those mix third-party press and English-only titles.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Protocol
from urllib.parse import urlencode
from xml.etree import ElementTree

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

from yuko.domain.steam import (
    STEAM_NEWS_SEEDS,
    SteamNewsAsk,
    SteamNewsFeed,
    SteamNewsItem,
    SteamNewsSeed,
)
from yuko.integrations.catalog_names import has_cyrillic
from yuko.integrations.steam import (
    DEFAULT_STEAM_STORE_BASE,
    store_locale,
)

logger = logging.getLogger(__name__)

_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.35
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=2.5, sock_read=4)
_NEWS_CACHE_TTL_SECONDS = 180
_USER_AGENT = "YukoCafeBot/1.0 (Steam store news)"
_PER_APP_FETCH = 5
_SEED_PER_APP = 3
_BLURB_LIMIT = 280
_TAG_RE = re.compile(r"<[^>]+>")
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

_NEWS_MARKERS = (
    "новин",
    "news",
    "що нового",
    "what's new",
    "whats new",
    "what is new",
)
_UNNAMED_MARKERS = (
    "новини steam",
    "новини стім",
    "новини стим",
    "steam news",
    "steam новини",
    "що нового в іграх",
    "що нового у іграх",
    "що нового в steam",
    "що нового в стім",
    "що нового у steam",
    "what's new in games",
    "whats new in games",
    "what is new in games",
    "what's new on steam",
    "game news",
    "новини ігор",
    "новини в іграх",
    "новини у іграх",
)
_ANIME_MARKERS = ("аніме", "anime", "манга", "manga")
_STEAM_MARKERS = ("steam", "стім", "стим")
_BOT_NOISE = re.compile(r"\b(yuko|юко|yoko|youko|юка|йоко)\b", re.IGNORECASE)
_BREVITY_NOISE = re.compile(
    r"\b(?:коротко|коротенько|стисло|коротше|briefly|shortly)\b",
    re.IGNORECASE,
)
_SENTENCE_ABBREV = frozenset(
    {"mr", "mrs", "ms", "dr", "st", "vs", "jr", "sr", "etc", "prof"}
)
_ACRONYM_DOT = re.compile(r"([^\W\d_])\.(?=[^\W\d_])", re.UNICODE)
_DOTTED_ACRONYM = re.compile(
    r"(?<![^\W\d_])(?:[^\W\d_]\.){2,}(?:[^\W\d_])?",
    re.UNICODE,
)
_STEAM_CUE = re.compile(
    r"\b(?:steam|стім|стим|стімі|стимі|стиме|стіму|стиму)\b",
    re.IGNORECASE,
)
_TITLE_CONNECTORS = frozenset(
    {
        "of",
        "the",
        "and",
        "a",
        "an",
        "in",
        "on",
        "to",
        "for",
        "vs",
        "de",
        "і",
        "й",
        "та",
        "в",
        "у",
        "на",
        "з",
        "зі",
        "із",
        "до",
        "про",
        "для",
    }
)
_MAX_TITLE_CONTINUATION_WORDS = 5
_ROMAN_SEQUEL = re.compile(r"^[ivxlcdm]+$", re.IGNORECASE)
_TITLE_FOLLOW_UP = frozenset(
    {
        "дякую",
        "thanks",
        "thank",
        "please",
        "будь",
        "ласка",
        "патч",
        "patch",
        "уже",
        "вже",
        "already",
        "вийшов",
        "вийшла",
        "вийшло",
        "вийшли",
        "вчора",
        "сьогодні",
        "today",
        "yesterday",
        "out",
        "is",
        "are",
        "was",
        "гра",
        "це",
        "нова",
        "новий",
        "розкажи",
        "далі",
        "покажи",
        "скинь",
        "steam",
        "стім",
        "стим",
        "news",
        "новини",
        "що",
        "нового",
        "latest",
        "about",
        "іграх",
        "ігри",
        "games",
    }
)
_ASK_NOISE = re.compile(
    r"\b("
    r"yuko|юко|yoko|youko|"
    r"steam|стім|стим|стімі|стимі|стиме|стіму|стиму|"
    r"news|новини|новина|новинах|"
    r"what(?:'s| is| are)?|whats|new|latest|"
    r"що|нового|нове|які|яка|"
    r"покажи|скинь|розкажи|please|будь\s*ласка|"
    r"коротко|коротенько|стисло|коротше|briefly|shortly|"
    r"у|в|на|про|для|the|a|an|of|for|in|on|about|"
    r"іграх|ігри|ігор|games|game|гра|гру"
    r")\b",
    re.IGNORECASE,
)


class SteamNewsSource(Protocol):
    """Official per-app Steam news. Misses and empty feeds stay honest."""

    async def news_for_app(
        self,
        app_id: int,
        *,
        language: str = "uk",
        game_name: str = "",
        limit: int = 5,
    ) -> SteamNewsFeed: ...

    async def seed_board(
        self,
        *,
        language: str = "uk",
        limit: int = 5,
        seeds: tuple[SteamNewsSeed, ...] = STEAM_NEWS_SEEDS,
    ) -> SteamNewsFeed: ...


def news_feed_url(base_url: str, app_id: int, *, language: str) -> str:
    """Official store RSS URL for one app. ``cc`` is upper-case to match the store."""
    lang, cc = store_locale(language)
    params = urlencode({"l": lang, "cc": cc.upper()})
    root = (base_url or DEFAULT_STEAM_STORE_BASE).rstrip("/")
    return f"{root}/feeds/news/app/{int(app_id)}/?{params}"


def format_news_date(published_at: datetime | None, *, language: str) -> str:
    if published_at is None:
        return ""
    stamp = published_at
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    stamp = stamp.astimezone(timezone.utc)
    if (language or "").strip().lower() == "en":
        return f"{stamp.day} {_EN_MONTHS[stamp.month - 1]} {stamp.year}"
    return f"{stamp.day} {_UK_MONTHS[stamp.month - 1]} {stamp.year}"


def plain_news_text(value: str, *, limit: int = _BLURB_LIMIT) -> str:
    text = html.unescape(value or "")
    text = _TAG_RE.sub(" ", text)
    text = " ".join(text.split()).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _parse_pub_date(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _child_text(node: ElementTree.Element, tag: str) -> str:
    child = node.find(tag)
    if child is None or child.text is None:
        return ""
    return str(child.text).strip()


def parse_news_rss(
    xml_text: str,
    *,
    app_id: int,
    game_name: str = "",
    language: str = "uk",
    limit: int = 5,
) -> tuple[SteamNewsItem, ...]:
    """Parse official store RSS into typed headlines. Malformed XML yields ()."""
    raw = (xml_text or "").strip()
    if not raw:
        return ()
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        return ()
    items: list[SteamNewsItem] = []
    for node in root.findall("./channel/item"):
        title = plain_news_text(_child_text(node, "title"), limit=180)
        link = _child_text(node, "link") or _child_text(node, "guid")
        if not title or not link.startswith("http"):
            continue
        published_at = _parse_pub_date(_child_text(node, "pubDate"))
        items.append(
            SteamNewsItem(
                app_id=app_id,
                game_name=game_name,
                title=title,
                published_at=published_at,
                date_label=format_news_date(published_at, language=language),
                blurb=plain_news_text(_child_text(node, "description")),
                url=link,
            )
        )
    items.sort(key=_item_sort_key, reverse=True)
    cap = max(1, limit)
    return tuple(items[:cap])


def feed_is_english_only(items: tuple[SteamNewsItem, ...], *, language: str) -> bool:
    """True when a Ukrainian chat received only English official headlines."""
    if (language or "").strip().lower() == "en" or not items:
        return False
    return not any(has_cyrillic(item.title) or has_cyrillic(item.blurb) for item in items)


def _item_sort_key(item: SteamNewsItem) -> datetime:
    if item.published_at is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    stamp = item.published_at
    if stamp.tzinfo is None:
        return stamp.replace(tzinfo=timezone.utc)
    return stamp


def merge_news_items(
    groups: tuple[tuple[SteamNewsItem, ...], ...],
    *,
    limit: int = 5,
) -> tuple[SteamNewsItem, ...]:
    merged: list[SteamNewsItem] = []
    seen: set[str] = set()
    for group in groups:
        for item in group:
            key = item.url or f"{item.app_id}:{item.title}"
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
    merged.sort(key=_item_sort_key, reverse=True)
    return tuple(merged[: max(1, limit)])


def _normalized_ask(text: str) -> str:
    return " ".join((text or "").lower().split())


def _token_before(text: str, index: int) -> str:
    end = index
    while end > 0 and text[end - 1].isspace():
        end -= 1
    start = end
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] in "'’"):
        start -= 1
    return text[start:end]


def _following_clause_words(text: str, index: int) -> list[str]:
    """Words after a period, stopping at later sentence punctuation."""
    words: list[str] = []
    cursor = index + 1
    length = len(text)
    while cursor < length:
        while cursor < length and text[cursor].isspace():
            cursor += 1
        if cursor >= length or text[cursor] in "?!.":
            break
        if not (text[cursor].isalnum() or text[cursor] in "'’"):
            cursor += 1
            continue
        start = cursor
        while cursor < length and (text[cursor].isalnum() or text[cursor] in "'’"):
            cursor += 1
        words.append(text[start:cursor])
    return words


def _is_sequel_token(word: str) -> bool:
    if not word:
        return False
    if word.isdigit():
        return True
    return len(word) >= 2 and word.isupper() and _ROMAN_SEQUEL.fullmatch(word) is not None


def _is_request_word(word: str) -> bool:
    """True for request or follow-up wording that is not part of a game title."""
    if not word:
        return False
    lower = word.lower()
    if lower in _TITLE_FOLLOW_UP:
        return True
    return (
        _STEAM_CUE.fullmatch(word) is not None
        or _BREVITY_NOISE.fullmatch(word) is not None
        or _BOT_NOISE.fullmatch(word) is not None
    )


def _is_title_particle(word: str) -> bool:
    """Articles and connectors that belong to a title only beside a title word."""
    lower = word.lower()
    return lower in _TITLE_CONNECTORS or lower == "new"


def _is_title_content_word(word: str, *, lowercase_ok: bool) -> bool:
    if not word or _is_request_word(word) or _is_title_particle(word):
        return False
    if _is_sequel_token(word) or word[0].isupper():
        return True
    return lowercase_ok and any(char.isalnum() for char in word)


def _title_continuation_len(words: list[str]) -> int:
    """Keep the named-game tail and stop at request wording.

    A sequel number may carry a one-word or lowercase subtitle. Without a
    sequel, a subtitle still needs two title words. Particles such as
    ``the``, ``of``, and ``new`` stay only when a title word follows.
    """
    if not words:
        return 0
    start = 1 if _is_sequel_token(words[0]) else 0
    lowercase_ok = start == 1
    taken = start
    content = 0
    limit = start + _MAX_TITLE_CONTINUATION_WORDS
    while taken < len(words) and taken < limit:
        word = words[taken]
        if _is_request_word(word):
            break
        if _is_title_particle(word):
            taken += 1
            continue
        if not _is_title_content_word(word, lowercase_ok=lowercase_ok):
            break
        content += 1
        taken += 1
    while taken > start and _is_title_particle(words[taken - 1]):
        taken -= 1
    if start == 0 and content < 2:
        return 0
    return taken


def _looks_like_title_continuation(words: list[str]) -> bool:
    """True when a sequel number or multi-word subtitle starts the tail.

    Later request wording does not cancel that prefix. A single capitalized
    follow-up is ordinary prose, not a title continuation.
    """
    return _title_continuation_len(words) > 0


def _word_spans(text: str, start: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    cursor = start
    length = len(text)
    while cursor < length:
        while cursor < length and text[cursor].isspace():
            cursor += 1
        if cursor >= length or text[cursor] in "?!.":
            break
        if not (text[cursor].isalnum() or text[cursor] in "'’"):
            cursor += 1
            continue
        word_start = cursor
        while cursor < length and (text[cursor].isalnum() or text[cursor] in "'’"):
            cursor += 1
        spans.append((word_start, cursor))
    return spans


def _dotted_title_span(text: str) -> str | None:
    """Dotted acronym plus the title words that belong to that named game."""
    raw = text or ""
    match = _DOTTED_ACRONYM.search(raw)
    if match is None:
        return None
    spans = _word_spans(raw, match.end())
    words = [raw[start:end] for start, end in spans]
    keep = _title_continuation_len(words)
    end = match.end() if keep <= 0 else spans[keep - 1][1]
    return raw[match.start() : end]


def _period_ends_sentence(text: str, index: int) -> bool:
    """True for a sentence period, not an acronym, abbreviation, or ellipsis."""
    if index > 0 and text[index - 1] in ".…":
        return False
    if index + 1 < len(text) and text[index + 1] == ".":
        return False
    token = _token_before(text, index)
    nxt = index + 1
    if len(token) == 1 and token.isalpha():
        if nxt < len(text) and text[nxt].isalpha():
            return False
        cursor = nxt
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        if cursor >= len(text):
            return False
        following = _following_clause_words(text, index)
        if not following:
            return False
        return not _looks_like_title_continuation(following)
    if token.lower() in _SENTENCE_ABBREV:
        return False
    if nxt >= len(text) or text[nxt].isspace():
        return True
    return text[nxt].isalpha()


def _ask_clauses(text: str) -> tuple[str, ...]:
    """Split on sentence punctuation so a later clause cannot complete a news phrase.

    Dots inside titles such as ``S.T.A.L.K.E.R.`` or ``Mr. Prepper``, and pause
    ellipses, stay inside the same clause.
    """
    raw = text or ""
    clauses: list[str] = []
    start = 0
    index = 0
    length = len(raw)
    while index < length:
        char = raw[index]
        if char in "?!":
            part = raw[start:index].strip()
            if part:
                clauses.append(part)
            index += 1
            while index < length and raw[index] in "?!":
                index += 1
            start = index
            continue
        if char == "." and _period_ends_sentence(raw, index):
            part = raw[start:index].strip()
            if part:
                clauses.append(part)
            index += 1
            start = index
            continue
        index += 1
    tail = raw[start:].strip()
    if tail:
        clauses.append(tail)
    return tuple(clauses)


def _collapse_acronym_dots(text: str) -> str:
    """``S.T.A.L.K.E.R.`` → ``STALKER.`` so leftover letters are not stripped as noise."""
    collapsed = text or ""
    previous = None
    while previous != collapsed:
        previous = collapsed
        collapsed = _ACRONYM_DOT.sub(r"\1", collapsed)
    return collapsed


def _ask_for_unnamed_markers(text: str) -> str:
    """One clause with bot names, brevity fillers, and light punctuation removed."""
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = _BREVITY_NOISE.sub(" ", cleaned)
    cleaned = re.sub(r"(?:\.{2,}|…+\.?|\.+)", " ", cleaned)
    cleaned = re.sub(r"[,:;\"`]+", " ", cleaned)
    return " ".join(cleaned.lower().split())


def _message_steam_cued(text: str) -> bool:
    """Steam cue anywhere in the message, including a later sentence."""
    if _STEAM_CUE.search(text or ""):
        return True
    return any(
        marker in _ask_for_unnamed_markers(clause)
        for clause in _ask_clauses(text)
        for marker in _UNNAMED_MARKERS
    )


def _clause_looks_like_steam_news(clause: str) -> bool:
    lower = _normalized_ask(clause)
    if not lower:
        return False
    unnamed = _ask_for_unnamed_markers(clause)
    if any(marker in unnamed for marker in _UNNAMED_MARKERS):
        return True
    has_news = any(marker in lower for marker in _NEWS_MARKERS)
    if not has_news:
        return False
    if any(marker in lower for marker in _STEAM_MARKERS):
        return True
    return extract_steam_news_query(clause) is not None


def looks_like_steam_news(text: str) -> bool:
    """True for Steam / game news asks, not anime ``/news`` or bare «новини»."""
    lower = _normalized_ask(text)
    if not lower:
        return False
    if any(marker in lower for marker in _ANIME_MARKERS) and not any(
        marker in lower for marker in _STEAM_MARKERS
    ):
        return False
    return any(_clause_looks_like_steam_news(clause) for clause in _ask_clauses(text))


def extract_steam_news_query(text: str) -> str | None:
    """Game name left after stripping news / Steam phrasing. None = unnamed board."""
    span = _dotted_title_span(text or "")
    if span is not None:
        cleaned = _collapse_acronym_dots(span)
        cleaned = re.sub(r"[?!.,:;\"'`]+", " ", cleaned)
        cleaned = " ".join(cleaned.split()).strip()
        return cleaned or None
    cleaned = _collapse_acronym_dots(text or "")
    cleaned = _BOT_NOISE.sub(" ", cleaned)
    cleaned = _ASK_NOISE.sub(" ", cleaned)
    cleaned = re.sub(r"[?!.,:;\"'`]+", " ", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 2:
        return None
    leftover = cleaned.lower()
    if leftover in {"steam", "стім", "стим", "ігри", "games", "гра"}:
        return None
    return cleaned


def parse_steam_news_ask(text: str) -> SteamNewsAsk | None:
    if not looks_like_steam_news(text):
        return None
    for clause in _ask_clauses(text):
        if not _clause_looks_like_steam_news(clause):
            continue
        query = extract_steam_news_query(clause)
        if query is None:
            return SteamNewsAsk(named=False, query=None, steam_cued=True)
        return SteamNewsAsk(
            named=True,
            query=query,
            steam_cued=_message_steam_cued(text),
        )
    return None


class SteamNewsClient:
    """Public Steam store RSS client. Cache, small count, fail-fast."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_STEAM_STORE_BASE,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._base = (base_url or DEFAULT_STEAM_STORE_BASE).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._session = session
        self._cache: dict[str, tuple[datetime, tuple[SteamNewsItem, ...]]] = {}

    async def news_for_app(
        self,
        app_id: int,
        *,
        language: str = "uk",
        game_name: str = "",
        limit: int = 5,
    ) -> SteamNewsFeed:
        items = await self._items_for_app(
            app_id, language=language, game_name=game_name, limit=max(limit, _PER_APP_FETCH)
        )
        sliced = items[: max(1, limit)]
        return SteamNewsFeed(
            items=sliced,
            language=language,
            app_id=app_id,
            game_name=game_name,
            english_only=feed_is_english_only(sliced, language=language),
        )

    async def seed_board(
        self,
        *,
        language: str = "uk",
        limit: int = 5,
        seeds: tuple[SteamNewsSeed, ...] = STEAM_NEWS_SEEDS,
    ) -> SteamNewsFeed:
        async def _one(seed: SteamNewsSeed) -> tuple[SteamNewsItem, ...]:
            feed = await self.news_for_app(
                seed.app_id,
                language=language,
                game_name=seed.name_for(language),
                limit=_SEED_PER_APP,
            )
            return feed.items

        groups = await asyncio.gather(*(_one(seed) for seed in seeds), return_exceptions=True)
        collected: list[tuple[SteamNewsItem, ...]] = []
        for group in groups:
            if isinstance(group, BaseException):
                logger.warning("Steam news seed fetch failed: %s", type(group).__name__)
                continue
            collected.append(group)
        merged = merge_news_items(tuple(collected), limit=limit)
        return SteamNewsFeed(
            items=merged,
            language=language,
            english_only=feed_is_english_only(merged, language=language),
        )

    async def _items_for_app(
        self,
        app_id: int,
        *,
        language: str,
        game_name: str,
        limit: int,
    ) -> tuple[SteamNewsItem, ...]:
        cache_key = f"{language}:{app_id}:{game_name}"
        cached = self._cached(cache_key)
        if cached is not None:
            return cached[: max(1, limit)]
        url = news_feed_url(self._base, app_id, language=language)
        xml_text = await self._get_text(url, f"news:{app_id}")
        items = parse_news_rss(
            xml_text or "",
            app_id=app_id,
            game_name=game_name,
            language=language,
            limit=max(limit, _PER_APP_FETCH),
        )
        self._cache[cache_key] = (datetime.now(), items)
        return items[: max(1, limit)]

    def _cached(self, key: str) -> tuple[SteamNewsItem, ...] | None:
        hit = self._cache.get(key)
        if hit is None:
            return None
        fetched_at, items = hit
        if datetime.now() - fetched_at > timedelta(seconds=_NEWS_CACHE_TTL_SECONDS):
            self._cache.pop(key, None)
            return None
        return items

    async def _get_text(self, url: str, label: str) -> str | None:
        headers = {
            "User-Agent": _USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        }
        for attempt in range(1, self._max_attempts + 1):
            try:
                async with session_scope(
                    self._session,
                    timeout=self._timeout,
                    headers=headers,
                    session_cls=aiohttp.ClientSession,
                ) as session:
                    async with session.get(
                        url,
                        headers=headers,
                        **request_timeout_kwargs(self._session, self._timeout),
                    ) as response:
                        if response.status == 404:
                            return None
                        try:
                            body = await response.text()
                        except Exception:
                            body = None
                        if response.status == 200:
                            return body
                        if response.status >= 500 and attempt < self._max_attempts:
                            await asyncio.sleep(self._retry_delay)
                            continue
                        logger.warning("Steam %s returned %s", label, response.status)
                        return None
            except Exception as exc:
                if attempt < self._max_attempts:
                    logger.info(
                        "Steam %s error on attempt %s: %s",
                        label,
                        attempt,
                        type(exc).__name__,
                    )
                    await asyncio.sleep(self._retry_delay)
                    continue
                logger.warning("Steam %s failed: %s", label, type(exc).__name__)
                return None
        return None
