"""Reusable catalog browse: menu → photo + blurb → next / menu.

Works for any named set (Primarchs, Genshin characters, …). Providers load
cards from live catalogs; blurbs stay sourced; missing art stays honest.

Primarch portraits: Wahapedia has none. Fandom ``pageimages`` CDN is
Cloudflare-blocked from this egress and from Telegram ``sendPhoto``. Live
attachable art comes from ``40k.gallery`` / ``artwork.40k.gallery`` instead.
"""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from yuko.agents.translate import PassthroughTranslator, Translator
from yuko.domain.catalog_browse import (
    CatalogBrowseAsk,
    CatalogBrowseSet,
    CatalogCard,
    parse_catalog_browse_ask,
)
from yuko.domain.franchise import CatalogEntry
from yuko.domain.view import Button, CallbackOutcome, PresentMode, RichDocument, Screen
from yuko.i18n import catalog
from yuko.data.tarot import TarotDeck
from yuko.integrations.catalog_names import default_cafe_display_names
from yuko.integrations.franchise import CatalogRegistry
from yuko.integrations.gallery40k import Gallery40kImageClient
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.catalog_browse_cache import (
    CatalogBrowseCache,
    CatalogBrowseCacheKey,
)
from yuko.services.memory import callback_data
from yuko.domain.metrics import MetricName
from yuko.services.metrics import MetricsRecorder, timed
from yuko.services.rich_docs import plain

PICK_TTL = timedelta(days=7)
GENSHIN_MENU_LIMIT = 12
MENU_COLUMNS = 2


def _adjacent_image_urls(cards: tuple[CatalogCard, ...], index: int) -> tuple[str, ...]:
    """Next then previous card portraits for disk-cache warm after deliver."""
    if len(cards) < 2:
        return ()
    current = cards[index % len(cards)].image_url
    urls: list[str] = []
    for offset in (1, -1):
        url = cards[(index + offset) % len(cards)].image_url
        if url and url != current and url not in urls:
            urls.append(url)
    return tuple(urls)

# Sourced faction labels for UA café cards (Wahapedia English → café UA).
_FACTION_UA: dict[str, str] = {
    "Space Marines": "Космодесант",
    "Thousand Sons": "Тисяча Синів",
    "World Eaters": "Ненажерливі",
    "Death Guard": "Гвардія Смерті",
    "Emperor's Children": "Діти Імператора",
}


def escape(value: object) -> str:
    return html.escape(str(value or ""), quote=False)


def truncate_blurb(text: str, limit: int = 320) -> str:
    value = " ".join((text or "").split()).strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def _normalize_faction_key(name: str) -> str:
    """Fold curly/straight apostrophes so Wahapedia labels hit the UA map."""
    text = (name or "").strip()
    for mark in ("\u2019", "\u2018", "\u02bc", "`"):
        text = text.replace(mark, "'")
    return text


def localize_faction(name: str, *, language: str) -> str:
    raw = (name or "").strip()
    if not raw:
        return raw
    if language == "en":
        return raw
    key = _normalize_faction_key(raw)
    return _FACTION_UA.get(key, _FACTION_UA.get(raw, raw))


class WarhammerPrimarchSource(Protocol):
    async def list_primarchs(self) -> list[CatalogEntry]: ...


class GenshinCharacterSource(Protocol):
    async def list_characters(self, *, limit: int = 12, offset: int = 0) -> list[CatalogEntry]: ...


class PrimarchImageSource(Protocol):
    async def image_url(self, name: str) -> str | None: ...


class CatalogBrowseService:
    """Board → pick / next → photo+blurb with menu navigation."""

    def __init__(
        self,
        pending: PendingActionRepository,
        catalogs: CatalogRegistry | None = None,
        *,
        warhammer: WarhammerPrimarchSource | None = None,
        genshin: GenshinCharacterSource | None = None,
        tarot: TarotDeck | None = None,
        primarch_images: PrimarchImageSource | None = None,
        translator: Translator | None = None,
        # Legacy test hook — ignored for live Primarch art (Fandom CDN blocked).
        fandom_images: object | None = None,
        metrics: MetricsRecorder | None = None,
        cache: CatalogBrowseCache | None = None,
    ) -> None:
        self._pending = pending
        self._catalogs = catalogs
        self._warhammer = warhammer
        self._genshin = genshin
        self._tarot = tarot if tarot is not None else TarotDeck()
        self._primarch_images: PrimarchImageSource | None = (
            primarch_images if primarch_images is not None else Gallery40kImageClient()
        )
        self._translator: Translator = translator or PassthroughTranslator()
        self._names = default_cafe_display_names()
        self._metrics = metrics
        # Injected in-process TTL cache (chat + set scoped). Default on so live
        # Меню / Далі reuse; tests may pass a custom cache or CatalogBrowseCache().
        self._cache = cache if cache is not None else CatalogBrowseCache()
        _ = fandom_images  # kept so older call sites do not break mid-rollout

    async def screen_for_ask(
        self,
        ask: CatalogBrowseAsk | None = None,
        *,
        text: str = "",
        language: str,
        chat_id: int,
        thread_id: int = 0,
    ) -> Screen | None:
        return await timed(
            self._metrics,
            MetricName.CATALOG_BROWSE_MENU,
            self._screen_for_ask(
                ask,
                text=text,
                language=language,
                chat_id=chat_id,
                thread_id=thread_id,
            ),
        )

    async def _screen_for_ask(
        self,
        ask: CatalogBrowseAsk | None = None,
        *,
        text: str = "",
        language: str,
        chat_id: int,
        thread_id: int = 0,
    ) -> Screen | None:
        parsed = ask or parse_catalog_browse_ask(text)
        if parsed is None:
            return None
        browse_set = await self.load_set(
            parsed.set_id,
            language=language,
            chat_id=chat_id,
            thread_id=thread_id,
        )
        if browse_set is None or not browse_set.cards:
            strings = catalog(language)
            return Screen(text=strings.CATALOG_BROWSE_EMPTY, html=True)
        return await self.menu_screen(
            browse_set,
            language=language,
            chat_id=chat_id,
            thread_id=thread_id,
        )

    def _cache_key(
        self,
        *,
        chat_id: int,
        set_id: str,
        language: str,
        thread_id: int = 0,
    ) -> CatalogBrowseCacheKey:
        return CatalogBrowseCacheKey(
            chat_id=chat_id,
            set_id=set_id,
            language=language,
            thread_id=thread_id,
        )

    async def load_set(
        self,
        set_id: str,
        *,
        language: str = "uk",
        chat_id: int | None = None,
        thread_id: int = 0,
    ) -> CatalogBrowseSet | None:
        key = (
            self._cache_key(
                chat_id=chat_id,
                set_id=set_id,
                language=language,
                thread_id=thread_id,
            )
            if chat_id is not None
            else None
        )
        if key is not None:
            cached = self._cache.get_set(key)
            if cached is not None:
                return cached

        browse_set = await self._fetch_set(set_id, language=language)
        if browse_set is None or not browse_set.cards:
            if key is not None:
                self._cache.invalidate(key)
            return None
        if key is not None:
            self._cache.put_set(key, browse_set)
        return browse_set

    async def _fetch_set(self, set_id: str, *, language: str) -> CatalogBrowseSet | None:
        if set_id == "warhammer40k:primarchs":
            return await self._load_primarchs(language=language)
        if set_id == "genshin:characters":
            return await self._load_genshin_characters(language=language)
        if set_id == "tarot:cards":
            return await self._load_tarot(language=language)
        return None

    async def open(self, payload: dict[str, Any], chat_id: int, thread_id: int = 0) -> CallbackOutcome:
        language = str(payload.get("language") or "uk")
        if language not in {"uk", "en"}:
            language = "uk"
        strings = catalog(language)
        action = str(payload.get("action") or "")
        set_id = str(payload.get("set_id") or "")
        browse_set = await self.load_set(
            set_id,
            language=language,
            chat_id=chat_id,
            thread_id=thread_id,
        )
        if browse_set is None or not browse_set.cards:
            return CallbackOutcome(toast=strings.CATALOG_BROWSE_EMPTY, alert=True)
        if action == "menu":
            screen = await timed(
                self._metrics,
                MetricName.CATALOG_BROWSE_MENU,
                self.menu_screen(
                    browse_set,
                    language=language,
                    chat_id=chat_id,
                    thread_id=thread_id,
                ),
            )
            return CallbackOutcome(edit=screen, changed=True, present=PresentMode.REPLACE)
        if action in {"show", "next", "pick"}:
            index = int(payload.get("index") or 0)
            if action == "next":
                index = (index + 1) % len(browse_set.cards)
            return await timed(
                self._metrics,
                MetricName.CATALOG_BROWSE_CARD,
                self.card_outcome(
                    browse_set,
                    index=index,
                    language=language,
                    chat_id=chat_id,
                    thread_id=thread_id,
                ),
            )
        return CallbackOutcome(toast=strings.CALLBACK_EXPIRED, alert=True)

    async def menu_screen(
        self,
        browse_set: CatalogBrowseSet,
        *,
        language: str,
        chat_id: int,
        thread_id: int,
    ) -> Screen:
        key = self._cache_key(
            chat_id=chat_id,
            set_id=browse_set.set_id,
            language=language,
            thread_id=thread_id,
        )
        cached_menu = self._cache.get_menu(key)
        if cached_menu is not None:
            return cached_menu

        strings = catalog(language)
        title = escape(browse_set.title)
        intro = browse_set.pick or strings.CATALOG_BROWSE_PICK
        rows = await self._menu_rows(
            browse_set,
            language=language,
            chat_id=chat_id,
            thread_id=thread_id,
        )
        # Keyboard-first: names live on the buttons only — no bullet dump above.
        screen = Screen(
            text=f"<b>{title}</b>\n\n{intro}",
            rows=rows,
            html=True,
            rich=RichDocument(
                kind="catalog_browse",
                title=plain(browse_set.title),
                intro=intro,
            ),
        )
        self._cache.put_menu(key, screen, browse_set=browse_set)
        return screen

    async def card_outcome(
        self,
        browse_set: CatalogBrowseSet,
        *,
        index: int,
        language: str,
        chat_id: int,
        thread_id: int,
    ) -> CallbackOutcome:
        strings = catalog(language)
        cards = browse_set.cards
        if not cards:
            return CallbackOutcome(toast=strings.CATALOG_BROWSE_EMPTY, alert=True)
        index = index % len(cards)
        card = cards[index]
        caption = self._caption(card, language=language)
        nav = await self._nav_rows(
            browse_set,
            index=index,
            language=language,
            chat_id=chat_id,
            thread_id=thread_id,
        )
        # Caption lives on the photo; post carries the keyboard. REPLACE prefers
        # editMessageMedia / edit text; presenter falls back to delete+send.
        post = Screen(text=caption, rows=nav, html=True)
        warm = _adjacent_image_urls(cards, index)
        if card.image_url:
            return CallbackOutcome(
                post=post,
                photo_url=card.image_url,
                photo_caption=caption,
                changed=True,
                present=PresentMode.REPLACE,
                cache_key=f"catalog-browse:{browse_set.set_id}:{card.key}",
                prefetch_urls=warm,
            )
        # No portrait — replace the menu / prior text card in place.
        return CallbackOutcome(edit=post, changed=True, present=PresentMode.REPLACE, prefetch_urls=warm)

    async def _load_primarchs(self, *, language: str) -> CatalogBrowseSet | None:
        client = self._warhammer
        if client is None and self._catalogs is not None:
            hit = self._catalogs.get("warhammer40k")
            if hit is not None and hasattr(hit, "list_primarchs"):
                client = hit  # type: ignore[assignment]
        if client is None:
            return None
        entries = await client.list_primarchs()
        if not entries:
            return None
        cards: list[CatalogCard] = []
        for entry in entries:
            image = entry.image_url
            if not image and self._primarch_images is not None:
                image = await self._primarch_images.image_url(entry.name)
            cards.append(
                await self._card_from_entry(entry, language=language, image_url=image)
            )
        title = "Примархи" if language != "en" else "Primarchs"
        return CatalogBrowseSet(
            set_id="warhammer40k:primarchs",
            title=title,
            cards=tuple(cards),
            franchise_id="warhammer40k",
        )

    async def _load_genshin_characters(self, *, language: str) -> CatalogBrowseSet | None:
        client = self._genshin
        if client is None and self._catalogs is not None:
            hit = self._catalogs.get("genshin")
            if hit is not None and hasattr(hit, "list_characters"):
                client = hit  # type: ignore[assignment]
        if client is None:
            return None
        entries = await client.list_characters(limit=GENSHIN_MENU_LIMIT, offset=0)
        if not entries:
            return None
        cards = [
            await self._card_from_entry(entry, language=language) for entry in entries
        ]
        title = "Персонажі Genshin" if language != "en" else "Genshin characters"
        return CatalogBrowseSet(
            set_id="genshin:characters",
            title=title,
            cards=tuple(cards),
            franchise_id="genshin",
        )

    async def _load_tarot(self, *, language: str) -> CatalogBrowseSet | None:
        deck = self._tarot.menu_cards()
        if not deck:
            return None
        english = language == "en"
        cards = tuple(
            CatalogCard(
                key=card.key,
                title=card.title_en if english else card.title_uk,
                blurb=card.blurb_en if english else card.blurb_uk,
                image_url=card.image_url,
                source_url=card.source_url,
                franchise_id="tarot",
            )
            for card in deck
        )
        return CatalogBrowseSet(
            set_id="tarot:cards",
            title="Tarot cards" if english else "Карти Таро",
            cards=cards,
            franchise_id="tarot",
            pick=(
                "Pick a card — I’ll show the picture and a short meaning."
                if english
                else "Обери карту — покажу зображення і коротке значення."
            ),
        )

    async def _card_from_entry(
        self,
        entry: CatalogEntry,
        *,
        language: str,
        image_url: str | None = None,
    ) -> CatalogCard:
        title = self._names.caption_name(
            entry.name,
            language=language,
            source=entry.franchise_id,
        )
        # Character blurb only — never dump Role / Edition / Loadout datasheet spam.
        summary = truncate_blurb(entry.summary)
        if language != "en" and summary:
            summary = truncate_blurb(await self._translator.translate(summary, language))
        bits: list[str] = []
        faction = entry.attribute("Faction") or entry.attribute("Element") or entry.attribute("Nation")
        if faction:
            label = "Фракція" if language != "en" else "Faction"
            if entry.attribute("Element"):
                label = "Елемент" if language != "en" else "Element"
            bits.append(f"{label}: {localize_faction(str(faction), language=language)}")
        if summary:
            bits.append(summary)
        blurb = "\n".join(bits)
        return CatalogCard(
            key=entry.entity_id or entry.name,
            title=title or entry.name,
            blurb=blurb,
            image_url=image_url if image_url is not None else entry.image_url,
            source_url=entry.source_url,
            franchise_id=entry.franchise_id,
        )

    def _caption(self, card: CatalogCard, *, language: str) -> str:
        strings = catalog(language)
        lines = [f"<b>{escape(card.title)}</b>"]
        if card.blurb:
            lines.append(escape(card.blurb))
        if not card.image_url:
            lines.append(strings.CATALOG_BROWSE_NO_PHOTO)
        return "\n".join(lines)

    async def _menu_rows(
        self,
        browse_set: CatalogBrowseSet,
        *,
        language: str,
        chat_id: int,
        thread_id: int,
    ) -> tuple[tuple[Button, ...], ...]:
        rows: list[tuple[Button, ...]] = []
        line: list[Button] = []
        for index, card in enumerate(browse_set.cards):
            line.append(
                await self._button(
                    text=card.title,
                    chat_id=chat_id,
                    thread_id=thread_id,
                    language=language,
                    set_id=browse_set.set_id,
                    action="pick",
                    index=index,
                )
            )
            if len(line) >= MENU_COLUMNS:
                rows.append(tuple(line))
                line = []
        if line:
            rows.append(tuple(line))
        return tuple(rows)

    async def _nav_rows(
        self,
        browse_set: CatalogBrowseSet,
        *,
        index: int,
        language: str,
        chat_id: int,
        thread_id: int,
    ) -> tuple[tuple[Button, ...], ...]:
        strings = catalog(language)
        next_btn = await self._button(
            text=strings.CATALOG_BROWSE_NEXT,
            chat_id=chat_id,
            thread_id=thread_id,
            language=language,
            set_id=browse_set.set_id,
            action="next",
            index=index,
        )
        menu_btn = await self._button(
            text=strings.CATALOG_BROWSE_MENU,
            chat_id=chat_id,
            thread_id=thread_id,
            language=language,
            set_id=browse_set.set_id,
            action="menu",
            index=index,
        )
        return ((next_btn, menu_btn),)

    async def _button(
        self,
        *,
        text: str,
        chat_id: int,
        thread_id: int,
        language: str,
        set_id: str,
        action: str,
        index: int = 0,
    ) -> Button:
        stored = await self._pending.add(
            kind="catalog_browse",
            chat_id=chat_id,
            thread_id=thread_id,
            owner_user_id=None,
            expires_at=datetime.now(timezone.utc) + PICK_TTL,
            payload={
                "action": action,
                "language": language,
                "set_id": set_id,
                "index": index,
            },
        )
        return Button(text=text[:40], callback_data=callback_data(stored.id, "open"))
