"""Reusable catalog browse: menu → photo + blurb → next / menu.

Works for any named set (Primarchs, Genshin characters, …). Providers load
cards from live catalogs; blurbs stay sourced; missing art stays honest.
"""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from yuko.domain.catalog_browse import (
    CatalogBrowseAsk,
    CatalogBrowseSet,
    CatalogCard,
    parse_catalog_browse_ask,
)
from yuko.domain.franchise import CatalogEntry
from yuko.domain.view import Button, CallbackOutcome, RichDocument, RichSection, Screen
from yuko.i18n import catalog
from yuko.integrations.catalog_names import default_cafe_display_names
from yuko.integrations.fandom_images import FandomPageImageClient
from yuko.integrations.franchise import CatalogRegistry
from yuko.repositories.pending_actions import PendingActionRepository
from yuko.services.memory import callback_data
from yuko.services.rich_docs import plain

PICK_TTL = timedelta(days=7)
GENSHIN_MENU_LIMIT = 12
MENU_COLUMNS = 2


def escape(value: object) -> str:
    return html.escape(str(value or ""), quote=False)


def truncate_blurb(text: str, limit: int = 320) -> str:
    value = " ".join((text or "").split()).strip()
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


class WarhammerPrimarchSource(Protocol):
    async def list_primarchs(self) -> list[CatalogEntry]: ...


class GenshinCharacterSource(Protocol):
    async def list_characters(self, *, limit: int = 12, offset: int = 0) -> list[CatalogEntry]: ...


class CatalogBrowseService:
    """Board → pick / next → photo+blurb with menu navigation."""

    def __init__(
        self,
        pending: PendingActionRepository,
        catalogs: CatalogRegistry | None = None,
        *,
        warhammer: WarhammerPrimarchSource | None = None,
        genshin: GenshinCharacterSource | None = None,
        fandom_images: FandomPageImageClient | None = None,
    ) -> None:
        self._pending = pending
        self._catalogs = catalogs
        self._warhammer = warhammer
        self._genshin = genshin
        self._fandom = fandom_images if fandom_images is not None else FandomPageImageClient()
        self._names = default_cafe_display_names()

    async def screen_for_ask(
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
        browse_set = await self.load_set(parsed.set_id, language=language)
        if browse_set is None or not browse_set.cards:
            strings = catalog(language)
            return Screen(text=strings.CATALOG_BROWSE_EMPTY, html=True)
        return await self.menu_screen(
            browse_set,
            language=language,
            chat_id=chat_id,
            thread_id=thread_id,
        )

    async def load_set(self, set_id: str, *, language: str = "uk") -> CatalogBrowseSet | None:
        if set_id == "warhammer40k:primarchs":
            return await self._load_primarchs(language=language)
        if set_id == "genshin:characters":
            return await self._load_genshin_characters(language=language)
        return None

    async def open(self, payload: dict[str, Any], chat_id: int, thread_id: int = 0) -> CallbackOutcome:
        language = str(payload.get("language") or "uk")
        if language not in {"uk", "en"}:
            language = "uk"
        strings = catalog(language)
        action = str(payload.get("action") or "")
        set_id = str(payload.get("set_id") or "")
        browse_set = await self.load_set(set_id, language=language)
        if browse_set is None or not browse_set.cards:
            return CallbackOutcome(toast=strings.CATALOG_BROWSE_EMPTY, alert=True)
        if action == "menu":
            screen = await self.menu_screen(
                browse_set,
                language=language,
                chat_id=chat_id,
                thread_id=thread_id,
            )
            return CallbackOutcome(edit=screen, changed=True)
        if action in {"show", "next", "pick"}:
            index = int(payload.get("index") or 0)
            if action == "next":
                index = (index + 1) % len(browse_set.cards)
            return await self.card_outcome(
                browse_set,
                index=index,
                language=language,
                chat_id=chat_id,
                thread_id=thread_id,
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
        strings = catalog(language)
        title = escape(browse_set.title)
        intro = strings.CATALOG_BROWSE_PICK
        rows = await self._menu_rows(
            browse_set,
            language=language,
            chat_id=chat_id,
            thread_id=thread_id,
        )
        items = tuple(card.title for card in browse_set.cards)
        return Screen(
            text=f"<b>{title}</b>\n\n{intro}",
            rows=rows,
            html=True,
            rich=RichDocument(
                kind="catalog_browse",
                title=plain(browse_set.title),
                intro=intro,
                sections=(RichSection(items=items),),
            ),
        )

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
        post = Screen(text=caption, rows=nav, html=True)
        if card.image_url:
            return CallbackOutcome(
                post=post,
                photo_url=card.image_url,
                photo_caption=caption,
                changed=True,
                cache_key=f"catalog-browse:{browse_set.set_id}:{card.key}",
            )
        # No portrait in catalog media — still show blurb + navigation.
        return CallbackOutcome(edit=post, changed=True)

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
            if not image and self._fandom is not None:
                image = await self._fandom.image_url(entry.name)
            cards.append(self._card_from_entry(entry, language=language, image_url=image))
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
        cards = tuple(self._card_from_entry(entry, language=language) for entry in entries)
        title = "Персонажі Genshin" if language != "en" else "Genshin characters"
        return CatalogBrowseSet(
            set_id="genshin:characters",
            title=title,
            cards=cards,
            franchise_id="genshin",
        )

    def _card_from_entry(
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
        bits = [truncate_blurb(entry.summary)]
        faction = entry.attribute("Faction") or entry.attribute("Element") or entry.attribute("Nation")
        if faction:
            label = "Фракція" if language != "en" else "Faction"
            if entry.attribute("Element"):
                label = "Елемент" if language != "en" else "Element"
            bits.insert(0, f"{label}: {faction}")
        blurb = "\n".join(part for part in bits if part)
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
