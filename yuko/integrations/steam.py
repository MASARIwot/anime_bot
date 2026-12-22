"""Steam game lookup via the public store.steampowered.com endpoints. No API key.

One live public host:
- ``/api/storesearch/`` resolves a name (UA or EN)
- ``/api/appdetails`` returns facts, price, platforms, and the header/capsule image

A miss stays a miss. Steam Web API (``api.steampowered.com``) needs a user key
and is not used. No stacked third-party fallbacks.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

import aiohttp

from yuko.integrations.http_session import request_timeout_kwargs, session_scope

from yuko.domain.steam import SteamGame
from yuko.integrations.catalog_names import (
    CatalogNameResolver,
    default_steam_name_resolver,
    has_cyrillic,
)

logger = logging.getLogger(__name__)

DEFAULT_STEAM_STORE_BASE = "https://store.steampowered.com"
STORE_SOURCE = "Steam store"

_MAX_ATTEMPTS = 2
_RETRY_DELAY_SECONDS = 0.35
_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=6, connect=2.5, sock_read=4)
_SEARCH_CACHE_TTL_SECONDS = 900
_DETAILS_CACHE_TTL_SECONDS = 900
_USER_AGENT = "YukoCafeBot/1.0 (Steam store lookup)"

STEAM_MATCH_KEYWORDS: tuple[str, ...] = (
    "steam",
    "стім",
    "стим",
    "стімі",
    "стиме",
    "стіму",
    "у steam",
    "в steam",
    "на steam",
    "steam store",
)

_GAME_ASK_WORDS: tuple[str, ...] = (
    "гра",
    "гру",
    "гри",
    "грою",
    "game",
    "games",
    "ігри",
)

_QUERY_NOISE = re.compile(
    r"\b("
    r"yuko|юко|yoko|youko|"
    r"steam|стім|стим|стімі|стиме|стіму|"
    r"what(?:'s| is| are)?|who(?:'s| is)?|tell me about|look up|search|"
    r"опиши|що|хто|розкажи|пошукай|знайди|скільки|коштує|ціна|price|cost|за|"
    r"такий|така|такі|таке|мені|про|у|в|на|"
    r"this|that|the|a|an|about|on|in|game|games|гра|гру|гри|грою|ігри|"
    r"photo|image|picture|header|capsule|poster|"
    r"фото|фотці|картинці|постер|обкладинк\w*|шапк\w*"
    r")\b",
    re.IGNORECASE,
)

_SKIP_NAME_RE = re.compile(
    r"\b("
    r"soundtrack|ost|demo|artbook|bundle|upgrade|dlc|"
    r"redkit|sdk|toolkit|"
    r"саундтрек|демо"
    r")\b",
    re.IGNORECASE,
)
_SUBTITLE_SEP_RE = re.compile(r"[:：—–-]")
_SEQUEL_TOKENS = frozenset({"2", "3", "4", "ii", "iii", "iv", "v", "vi"})
_SKIP_TYPES = frozenset({"dlc", "music", "demo", "advertising", "mod", "video", "series", "episode"})
_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_BOT_NOISE = re.compile(r"\b(yuko|юко|yoko|youko|юка|йоко)\b", re.IGNORECASE)


class SteamLookup(Protocol):
    async def search(self, query: str, *, language: str = "uk") -> SteamGame | None: ...

    def format_context(
        self,
        game: SteamGame,
        *,
        as_of: str | None = None,
        language: str = "uk",
    ) -> str: ...

    def miss_context(
        self,
        query: str,
        *,
        as_of: str | None = None,
        language: str = "uk",
    ) -> str: ...


def looks_like_steam_ask(text: str) -> bool:
    """True when the user is asking about Steam or a named PC game."""
    lower = f" {' '.join((text or '').lower().split())} "
    if any(keyword in lower for keyword in STEAM_MATCH_KEYWORDS):
        return True
    return any(f" {word} " in lower for word in _GAME_ASK_WORDS)


def extract_steam_query(text: str) -> str | None:
    """Best-effort game name after stripping Steam / ask phrasing."""
    cleaned = _BOT_NOISE.sub(" ", text or "")
    cleaned = _QUERY_NOISE.sub(" ", cleaned)
    cleaned = re.sub(r"[?!.,:;\"'`]+", " ", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 2:
        return None
    return cleaned


def store_locale(language: str) -> tuple[str, str]:
    """Steam ``l`` / ``cc`` for UA-first café traffic."""
    if (language or "").strip().lower() == "en":
        return "english", "us"
    return "ukrainian", "ua"


def _truncate(text: str, limit: int) -> str:
    value = re.sub(r"<[^>]+>", " ", text or "")
    value = " ".join(value.split()).strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def _normalize_name(value: str) -> str:
    text = (value or "").strip().lower().replace("ё", "е")
    text = text.replace("—", " ").replace("–", " ").replace("-", " ")
    text = _PUNCT_RE.sub(" ", text)
    return " ".join(text.split())


def _compact_name(value: str) -> str:
    return re.sub(r"[^a-z0-9а-яіїєґ]+", "", _normalize_name(value), flags=re.IGNORECASE)


def _strip_the(value: str) -> str:
    text = _normalize_name(value)
    if text.startswith("the "):
        return text[4:]
    return text


def _tokens(value: str) -> list[str]:
    return [part for part in _strip_the(value).split() if part]


def _wants_extra(query: str) -> bool:
    return _SKIP_NAME_RE.search(query or "") is not None


def _is_skipped_name(name: str, query: str) -> bool:
    if _wants_extra(query):
        return False
    return _SKIP_NAME_RE.search(name or "") is not None


def _allows_subtitle_prefix(query: str) -> bool:
    tokens = _tokens(query)
    if any(any(ch.isdigit() for ch in token) for token in tokens):
        return True
    if len(tokens) >= 2:
        return True
    compact = _compact_name(query)
    return len(compact) >= 10


def name_match_score(query: str, name: str) -> int:
    """Score how well a Steam title matches the user query. 0 = reject."""
    needle = _strip_the(query)
    title = _strip_the(name)
    if not needle or not title:
        return 0
    if needle == title:
        return 100
    if _compact_name(needle) and _compact_name(needle) == _compact_name(title):
        return 95
    q_tokens = _tokens(query)
    n_tokens = _tokens(name)
    if not q_tokens or len(n_tokens) < len(q_tokens):
        return 0
    if n_tokens[: len(q_tokens)] != q_tokens:
        return 0
    rest = n_tokens[len(q_tokens) :]
    if not rest:
        return 100
    if rest[0] in _SEQUEL_TOKENS and not any(token in _SEQUEL_TOKENS for token in q_tokens):
        return 0
    if not _allows_subtitle_prefix(query):
        return 0
    # Subtitle / edition tail after a numbered or multi-word title.
    # Require a separator so "Witcher 3" does not match "Witcher 3 REDkit".
    if not _SUBTITLE_SEP_RE.search(name or ""):
        return 0
    raw_name = _normalize_name(name)
    raw_query = _normalize_name(query)
    stripped_name = _strip_the(name)
    if stripped_name.startswith(needle + " ") or raw_name.startswith(raw_query + " "):
        return 80
    return 0


def rank_store_items(query: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Closest app rows first; never treat Steam's first hit as authoritative."""
    scored: list[tuple[int, int, int, dict[str, Any]]] = []
    for index, item in enumerate(items):
        if str(item.get("type") or "app").lower() not in {"app", "game"}:
            continue
        name = str(item.get("name") or "").strip()
        if not name or _is_skipped_name(name, query):
            continue
        score = name_match_score(query, name)
        if score <= 0:
            continue
        scored.append((score, -len(_normalize_name(name)), -index, item))
    scored.sort(reverse=True)
    return [row[3] for row in scored]


def pick_store_item(query: str, items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Choose the closest app row; never take the first search hit blindly."""
    ranked = rank_store_items(query, items)
    return ranked[0] if ranked else None


def _platform_labels(payload: Any) -> tuple[str, ...]:
    if not isinstance(payload, dict):
        return ()
    labels: list[str] = []
    if payload.get("windows"):
        labels.append("Windows")
    if payload.get("mac"):
        labels.append("Mac")
    if payload.get("linux"):
        labels.append("Linux")
    return tuple(labels)


def ua_store_price(label: str) -> str:
    """UA user-facing Steam price copy: грн, not UAH or ₴."""
    text = (label or "").strip()
    if not text:
        return text
    text = re.sub(r"\bUAH\b", "грн", text, flags=re.IGNORECASE)
    if "₴" in text:
        text = text.replace("₴", " грн")
        text = " ".join(text.split())
    return text


def _price_label(data: dict[str, Any], *, language: str) -> str:
    if data.get("is_free"):
        return "Free" if language == "en" else "безкоштовно"
    overview = data.get("price_overview")
    label = ""
    if isinstance(overview, dict):
        formatted = str(overview.get("final_formatted") or "").strip()
        if formatted:
            discount = overview.get("discount_percent")
            if isinstance(discount, int) and discount > 0:
                initial = str(overview.get("initial_formatted") or "").strip()
                if initial:
                    label = (
                        f"{formatted} (−{discount}%, було {initial})"
                        if language != "en"
                        else f"{formatted} (−{discount}%, was {initial})"
                    )
            if not label:
                label = formatted
        elif language != "en":
            currency = str(overview.get("currency") or "").strip()
            final = overview.get("final")
            if currency and final not in (None, ""):
                try:
                    amount = int(final) / 100
                    pretty = f"{amount:.0f}" if amount.is_integer() else f"{amount:.2f}"
                    label = f"{pretty} {currency}"
                except (TypeError, ValueError):
                    label = ""
    if not label:
        label = "not listed" if language == "en" else "немає у відкритих даних"
    if language != "en":
        return ua_store_price(label)
    return label


def _image_from_details(data: dict[str, Any]) -> str | None:
    for key in ("header_image", "capsule_image", "capsule_imagev5"):
        url = str(data.get(key) or "").strip()
        if url.startswith("http"):
            return url
    return None


class SteamStoreClient:
    """Public Steam store search + appdetails. No API key."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_STEAM_STORE_BASE,
        timeout: aiohttp.ClientTimeout | None = None,
        max_attempts: int = _MAX_ATTEMPTS,
        retry_delay: float = _RETRY_DELAY_SECONDS,
        name_resolver: CatalogNameResolver | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self._base = (base_url or DEFAULT_STEAM_STORE_BASE).rstrip("/")
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._max_attempts = max(1, max_attempts)
        self._retry_delay = max(0.0, retry_delay)
        self._names = name_resolver or default_steam_name_resolver()
        self._session = session
        self._search_cache: dict[str, tuple[datetime, list[dict[str, Any]]]] = {}
        self._game_cache: dict[str, tuple[datetime, SteamGame]] = {}

    async def search(self, query: str, *, language: str = "uk") -> SteamGame | None:
        needle = (query or "").strip()
        if not needle:
            return None
        cache_key = f"{language}:{needle.lower()}"
        cached = self._cached_game(cache_key)
        if cached is not None:
            return cached

        candidates = list(self._names.candidates(needle))
        if needle not in candidates:
            candidates.append(needle)

        seen_ids: set[int] = set()
        for candidate in candidates:
            items = await self._store_search(candidate)
            ranked = rank_store_items(candidate, items) or rank_store_items(needle, items)
            for match in ranked:
                try:
                    app_id = int(match.get("id"))
                except (TypeError, ValueError):
                    continue
                if app_id in seen_ids:
                    continue
                seen_ids.add(app_id)
                game = await self.get(app_id, language=language)
                if game is None:
                    continue
                self._game_cache[cache_key] = (datetime.now(), game)
                return game
        return None

    async def get(self, app_id: int, *, language: str = "uk") -> SteamGame | None:
        cache_key = f"{language}:{app_id}"
        cached = self._cached_game(cache_key)
        if cached is not None:
            return cached
        lang, cc = store_locale(language)
        params = urlencode(
            {
                "appids": str(app_id),
                "l": lang,
                "cc": cc,
                "filters": "basic,price_overview,platforms",
            }
        )
        payload = await self._get_json(f"/api/appdetails?{params}", f"appdetails:{app_id}")
        if not isinstance(payload, dict):
            return None
        row = payload.get(str(app_id))
        if not isinstance(row, dict) or not row.get("success"):
            return None
        data = row.get("data")
        if not isinstance(data, dict):
            return None
        kind = str(data.get("type") or "game").strip().lower()
        name = str(data.get("name") or "").strip()
        if not name:
            return None
        if kind in _SKIP_TYPES and not _wants_extra(name):
            return None
        game = SteamGame(
            app_id=app_id,
            name=name,
            price=_price_label(data, language=language),
            platforms=_platform_labels(data.get("platforms")),
            summary=_truncate(str(data.get("short_description") or ""), 280),
            image_url=_image_from_details(data),
            source_url=f"https://store.steampowered.com/app/{app_id}",
            is_free=bool(data.get("is_free")),
        )
        self._game_cache[cache_key] = (datetime.now(), game)
        return game

    def format_context(
        self,
        game: SteamGame,
        *,
        as_of: str | None = None,
        language: str = "uk",
    ) -> str:
        stamp = f", {as_of}" if as_of else ""
        platforms = ", ".join(game.platforms) if game.platforms else (
            "unknown" if language == "en" else "невідомо"
        )
        if language == "en":
            lines = [
                f"[Live Steam store data{stamp}]",
                f"Name: {game.name}",
                f"Price: {game.price}",
                f"Platforms: {platforms}",
            ]
            if game.summary:
                lines.append(f"Description: {game.summary}")
            if game.source_url:
                lines.append(f"URL: {game.source_url}")
            if game.image_url:
                lines.append(f"Image: {game.image_url}")
                lines.append(
                    "Official Steam header image is available. "
                    "Telegram will attach it — do not say you cannot send images."
                )
            else:
                lines.append("No Steam header image URL in live data.")
            lines.append("Use only these live facts. Do not invent price, platforms, or a description.")
            return "\n".join(lines)
        lines = [
            f"[Живі дані Steam{stamp}]",
            f"Назва: {game.name}",
            f"Ціна: {game.price}",
            f"Платформи: {platforms}",
        ]
        if game.summary:
            lines.append(f"Опис: {game.summary}")
        if game.source_url:
            lines.append(f"URL: {game.source_url}")
        if game.image_url:
            lines.append(f"Зображення: {game.image_url}")
            lines.append(
                "Офіційна шапка Steam доступна. Telegram її прикріпить — "
                "не кажи, що не можеш надіслати зображення."
            )
        else:
            lines.append("Прямого URL шапки Steam у живих даних немає.")
        lines.append("Бери лише ці живі факти. Не вигадуй ціну, платформи чи опис.")
        return "\n".join(lines)

    def miss_context(self, query: str, *, as_of: str | None = None, language: str = "uk") -> str:
        stamp = f" as of {as_of}" if as_of else ""
        if language == "en":
            return (
                f"[Steam store lookup for {query!r} returned nothing{stamp}. "
                "Say you could not find that game on Steam. Do not invent price or facts.]"
            )
        stamp_uk = f" станом на {as_of}" if as_of else ""
        return (
            f"[Пошук у Steam за {query!r} нічого не дав{stamp_uk}. "
            "Скажи чесно, що такої гри в Steam не знайшла. Не вигадуй ціну чи факти.]"
        )

    async def _store_search(self, term: str) -> list[dict[str, Any]]:
        needle = (term or "").strip()
        if not needle:
            return []
        lang = "ukrainian" if has_cyrillic(needle) else "english"
        cc = "ua" if lang == "ukrainian" else "us"
        cache_key = f"{lang}:{needle.lower()}"
        cached = self._cached_search(cache_key)
        if cached is not None:
            return cached
        params = urlencode({"term": needle, "l": lang, "cc": cc})
        payload = await self._get_json(f"/api/storesearch/?{params}", f"storesearch:{needle}")
        items: list[dict[str, Any]] = []
        if isinstance(payload, dict):
            raw_items = payload.get("items") or []
            if isinstance(raw_items, list):
                items = [item for item in raw_items if isinstance(item, dict)]
        self._search_cache[cache_key] = (datetime.now(), items)
        return list(items)

    def _cached_search(self, key: str) -> list[dict[str, Any]] | None:
        hit = self._search_cache.get(key)
        if hit is None:
            return None
        fetched_at, items = hit
        if datetime.now() - fetched_at > timedelta(seconds=_SEARCH_CACHE_TTL_SECONDS):
            self._search_cache.pop(key, None)
            return None
        return list(items)

    def _cached_game(self, key: str) -> SteamGame | None:
        hit = self._game_cache.get(key)
        if hit is None:
            return None
        fetched_at, game = hit
        if datetime.now() - fetched_at > timedelta(seconds=_DETAILS_CACHE_TTL_SECONDS):
            self._game_cache.pop(key, None)
            return None
        return game

    async def _get_json(self, path: str, label: str) -> Any | None:
        url = f"{self._base}{path}"
        headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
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
                            data = await response.json(content_type=None)
                        except Exception:
                            data = None
                        if response.status == 200:
                            return data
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
