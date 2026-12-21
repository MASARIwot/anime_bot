"""Catalog browse in-process cache: chat isolation, TTL, and hit path."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from yuko.domain.catalog_browse import CatalogBrowseAsk, CatalogBrowseSet, CatalogCard
from yuko.domain.franchise import CatalogEntry
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.services.catalog_browse import CatalogBrowseService
from yuko.services.catalog_browse_cache import (
    CatalogBrowseCache,
    CatalogBrowseCacheKey,
)
from yuko.domain.view import Button, Screen


class _CountingWarhammer:
    def __init__(self, entries: list[CatalogEntry]) -> None:
        self.entries = entries
        self.calls = 0

    async def list_primarchs(self) -> list[CatalogEntry]:
        self.calls += 1
        return list(self.entries)


class _CountingGenshin:
    def __init__(self, entries: list[CatalogEntry]) -> None:
        self.entries = entries
        self.calls = 0

    async def list_characters(self, *, limit: int = 12, offset: int = 0) -> list[CatalogEntry]:
        self.calls += 1
        return list(self.entries)[offset : offset + limit]


class _EmptyWarhammer:
    calls = 0

    async def list_primarchs(self) -> list[CatalogEntry]:
        type(self).calls += 1
        return []


class _FakeImages:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def image_url(self, name: str) -> str | None:
        self.calls.append(name)
        return f"https://example.test/{name.replace(' ', '-')}.jpg"


class _Passthrough:
    async def translate(self, text: str, language: str = "uk") -> str:
        return text


def _primarch(name: str, entity_id: str) -> CatalogEntry:
    return CatalogEntry(
        franchise_id="warhammer40k",
        kind="character",
        entity_id=entity_id,
        name=name,
        summary=f"{name} summary.",
        source_url=f"https://example.test/{entity_id}",
        attributes={"Faction": "Space Marines"},
    )


def _genshin(name: str, entity_id: str) -> CatalogEntry:
    return CatalogEntry(
        franchise_id="genshin",
        kind="character",
        entity_id=entity_id,
        name=name,
        summary=f"{name} summary.",
        source_url=f"https://example.test/{entity_id}",
        image_url=f"https://example.test/{entity_id}.png",
        attributes={"Element": "Hydro"},
    )


def test_cache_key_isolates_chat_and_set() -> None:
    cache = CatalogBrowseCache()
    cards = (
        CatalogCard(key="1", title="A", blurb="b"),
    )
    primarchs = CatalogBrowseSet(
        set_id="warhammer40k:primarchs",
        title="Примархи",
        cards=cards,
        franchise_id="warhammer40k",
    )
    genshin = CatalogBrowseSet(
        set_id="genshin:characters",
        title="Genshin",
        cards=cards,
        franchise_id="genshin",
    )
    chat_a = CatalogBrowseCacheKey(chat_id=-1, set_id="warhammer40k:primarchs", language="uk")
    chat_b = CatalogBrowseCacheKey(chat_id=-2, set_id="warhammer40k:primarchs", language="uk")
    other_set = CatalogBrowseCacheKey(chat_id=-1, set_id="genshin:characters", language="uk")

    cache.put_set(chat_a, primarchs)
    cache.put_set(other_set, genshin)

    assert cache.get_set(chat_a) is primarchs
    assert cache.get_set(chat_b) is None
    assert cache.get_set(other_set) is genshin
    assert cache.get_set(chat_a).set_id != cache.get_set(other_set).set_id


def test_cache_ttl_expires_entry() -> None:
    now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    clock = {"t": now}

    def _clock() -> datetime:
        return clock["t"]

    cache = CatalogBrowseCache(ttl=timedelta(minutes=30), clock=_clock)
    key = CatalogBrowseCacheKey(chat_id=7, set_id="genshin:characters", language="uk")
    browse_set = CatalogBrowseSet(
        set_id="genshin:characters",
        title="Genshin",
        cards=(CatalogCard(key="x", title="Furina", blurb=""),),
        franchise_id="genshin",
    )
    cache.put_set(key, browse_set)
    assert cache.get_set(key) is browse_set

    clock["t"] = now + timedelta(minutes=29)
    assert cache.get_set(key) is browse_set

    clock["t"] = now + timedelta(minutes=31)
    assert cache.get_set(key) is None
    assert len(cache) == 0


def test_cache_invalidate_drops_menu_and_set() -> None:
    cache = CatalogBrowseCache()
    key = CatalogBrowseCacheKey(chat_id=1, set_id="warhammer40k:primarchs", language="uk")
    browse_set = CatalogBrowseSet(
        set_id="warhammer40k:primarchs",
        title="Примархи",
        cards=(CatalogCard(key="1", title="Angron", blurb=""),),
        franchise_id="warhammer40k",
    )
    menu = Screen(text="menu", rows=((Button(text="A", callback_data="cb:1:open"),),))
    cache.put_set(key, browse_set)
    cache.put_menu(key, menu)
    assert cache.get_menu(key) is menu

    cache.invalidate(key)
    assert cache.get_set(key) is None
    assert cache.get_menu(key) is None


@pytest.mark.asyncio
async def test_load_set_hit_skips_second_source_call(sessions) -> None:
    warhammer = _CountingWarhammer([_primarch("Angron", "1")])
    images = _FakeImages()
    cache = CatalogBrowseCache()
    service = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        warhammer=warhammer,
        primarch_images=images,  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=cache,
    )
    first = await service.load_set(
        "warhammer40k:primarchs", language="uk", chat_id=-55, thread_id=0
    )
    second = await service.load_set(
        "warhammer40k:primarchs", language="uk", chat_id=-55, thread_id=0
    )
    assert first is not None and second is not None
    assert first.cards[0].key == second.cards[0].key
    assert warhammer.calls == 1
    assert images.calls == ["Angron"]


@pytest.mark.asyncio
async def test_chat_isolation_does_not_reuse_other_chat_set(sessions) -> None:
    warhammer = _CountingWarhammer([_primarch("Fulgrim", "2")])
    service = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        warhammer=warhammer,
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    await service.load_set("warhammer40k:primarchs", language="uk", chat_id=-10)
    await service.load_set("warhammer40k:primarchs", language="uk", chat_id=-20)
    assert warhammer.calls == 2


@pytest.mark.asyncio
async def test_catalog_kind_isolation_genshin_vs_primarchs(sessions) -> None:
    warhammer = _CountingWarhammer([_primarch("Angron", "1")])
    genshin = _CountingGenshin([_genshin("Furina", "89")])
    service = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        warhammer=warhammer,
        genshin=genshin,
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    await service.load_set("warhammer40k:primarchs", language="uk", chat_id=-1)
    await service.load_set("genshin:characters", language="uk", chat_id=-1)
    await service.load_set("warhammer40k:primarchs", language="uk", chat_id=-1)
    await service.load_set("genshin:characters", language="uk", chat_id=-1)
    assert warhammer.calls == 1
    assert genshin.calls == 1


@pytest.mark.asyncio
async def test_menu_callback_reuses_cached_screen(sessions) -> None:
    pending = PostgresPendingActionRepository(sessions)
    warhammer = _CountingWarhammer(
        [
            _primarch("Angron", "1"),
            _primarch("Fulgrim", "2"),
        ]
    )
    service = CatalogBrowseService(
        pending,
        warhammer=warhammer,
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=CatalogBrowseCache(),
    )
    first = await service.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-77,
        thread_id=0,
    )
    assert first is not None
    assert warhammer.calls == 1

    from yuko.services.callbacks import CallbackService
    from yuko.services.memory import MemoryService
    from yuko.services.privacy import PrivacyService
    from yuko.repositories.users import PostgresUserRepository
    from yuko.repositories.facts import PostgresFactRepository
    from tests.yuko.fakes import FakeSensitivity

    callbacks = CallbackService(
        pending,
        MemoryService(
            PostgresFactRepository(sessions),
            pending,
            FakeSensitivity(),
        ),
        PrivacyService(PostgresUserRepository(sessions)),
        PostgresUserRepository(sessions),
        catalog_browse=service,
    )
    pick = first.rows[0][0]
    card = await callbacks.handle(pick.callback_data, actor_id=1, chat_id=-77)
    assert card.post is not None
    menu_btn = card.post.rows[0][1]
    menu = await callbacks.handle(menu_btn.callback_data, actor_id=1, chat_id=-77)
    assert menu.edit is not None
    assert menu.edit.text == first.text
    assert menu.edit.rows == first.rows
    assert warhammer.calls == 1


@pytest.mark.asyncio
async def test_empty_source_after_ttl_clears_cache(sessions) -> None:
    now = datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc)
    clock = {"t": now}

    def _clock() -> datetime:
        return clock["t"]

    warhammer = _CountingWarhammer([_primarch("Angron", "1")])
    cache = CatalogBrowseCache(ttl=timedelta(seconds=5), clock=_clock)
    service = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        warhammer=warhammer,
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=cache,
    )
    key = CatalogBrowseCacheKey(
        chat_id=-9, set_id="warhammer40k:primarchs", language="uk"
    )
    warm = await service.load_set(
        "warhammer40k:primarchs", language="uk", chat_id=-9
    )
    assert warm is not None
    assert cache.get_set(key) is not None

    service._warhammer = _EmptyWarhammer()  # type: ignore[assignment]
    clock["t"] = now + timedelta(seconds=6)
    miss = await service.load_set(
        "warhammer40k:primarchs", language="uk", chat_id=-9
    )
    assert miss is None
    assert cache.get_set(key) is None


@pytest.mark.asyncio
async def test_ttl_expiry_forces_reload(sessions) -> None:
    now = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
    clock = {"t": now}

    def _clock() -> datetime:
        return clock["t"]

    warhammer = _CountingWarhammer([_primarch("Angron", "1")])
    cache = CatalogBrowseCache(ttl=timedelta(seconds=10), clock=_clock)
    service = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        warhammer=warhammer,
        primarch_images=_FakeImages(),  # type: ignore[arg-type]
        translator=_Passthrough(),  # type: ignore[arg-type]
        cache=cache,
    )
    await service.load_set("warhammer40k:primarchs", language="uk", chat_id=-3)
    clock["t"] = now + timedelta(seconds=11)
    await service.load_set("warhammer40k:primarchs", language="uk", chat_id=-3)
    assert warhammer.calls == 2
