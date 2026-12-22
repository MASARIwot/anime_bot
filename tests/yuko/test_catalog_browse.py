from __future__ import annotations

from unittest.mock import patch

import pytest

from tests.yuko.fakes import FakeGenshinCatalog, FakeIntent, FakeReply, FakeSensitivity
from tests.yuko.helpers import build_turns, turn
from yuko.domain.catalog_browse import (
    CatalogBrowseAsk,
    looks_like_catalog_browse,
    parse_catalog_browse_ask,
)
from yuko.domain.franchise import CatalogEntry
from yuko.domain.turn import ReplyDraft
from yuko.integrations.franchise import CatalogRegistry
from yuko.integrations.fandom_images import FandomPageImageClient
from yuko.integrations.gallery40k import Gallery40kImageClient
from yuko.integrations.warhammer40k import (
    PRIMARCH_NAME_KEYS,
    Warhammer40kCatalogClient,
    _primarch_name_key,
    parse_wahapedia_csv,
)
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.services.catalog_browse import CatalogBrowseService, localize_faction
from yuko.services.callbacks import CallbackService
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from yuko.repositories.users import PostgresUserRepository
from yuko.repositories.facts import PostgresFactRepository


_DATASHEETS = """id|name|faction_id|source_id|legend|role|loadout|transport|virtual|is_support|leader_head|leader_footer|damaged_w|damaged_description|link|
000000138|Roboute Guilliman|SM|000000139|In one of Guilliman's hands blazes the burning Emperor's Sword.|Monster Epic Hero|<b>Sword</b>.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/space-marines/Roboute-Guilliman|
000002682|Lion El’jonson|SM|000000023|Lion El’Jonson stalks from mist-wreathed shadow realms.|Monster Epic Hero|<b>Fealty</b>.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/space-marines/Lion-El-jonson|
000001031|Magnus The Red|TS|000000012|None dare meet the one-eyed gaze of the Crimson King.|Monster Epic Hero|<b>Blade</b>.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/thousand-sons/Magnus-The-Red|
000002621|Angron|WE|000000210|Angron is rage given immortal form.|Monster Epic Hero|<b>Axes</b>.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/world-eaters/Angron|
000001377|Mortarion|DG|000000014|To stand in Mortarion’s presence is lethal.|Monster Epic Hero|<b>Silence</b>.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/death-guard/Mortarion|
000004077|Fulgrim|EC|000000280|Fulgrim embodies the depravity of his Legion.|Monster Epic Hero|<b>Blades</b>.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/emperor-s-children/Fulgrim|
000002726|Vulkan He’stan|SM|000000021|Forgefather with the weapons of his Primarch.|Infantry Epic Hero|<b>Spear</b>.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/space-marines/Vulkan-He-stan|
000000700|Leman Russ Battle Tank|AM|000000016|Core battle tank.|Vehicle|<b>Cannon</b>.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/astra-militarum/Leman-Russ-Battle-Tank|
"""

_FACTIONS = """id|name|link|
SM|Space Marines|https://wahapedia.ru/wh40k11ed/factions/space-marines|
TS|Thousand Sons|https://wahapedia.ru/wh40k11ed/factions/thousand-sons|
WE|World Eaters|https://wahapedia.ru/wh40k11ed/factions/world-eaters|
DG|Death Guard|https://wahapedia.ru/wh40k11ed/factions/death-guard|
EC|Emperor's Children|https://wahapedia.ru/wh40k11ed/factions/emperor-s-children|
AM|Astra Militarum|https://wahapedia.ru/wh40k11ed/factions/astra-militarum|
"""

_MODELS = """datasheet_id|line|name|M|T|Sv|inv_sv|inv_sv_descr|W|Ld|OC|base_size|base_size_descr|
000000138|1|Roboute Guilliman|8"|10|2+|4||16|5+|4|60mm||
"""


class _ScriptedSession:
    responses: dict[str, tuple[int, str]] = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url, **_kwargs):
        return _ScriptedResponse(url)


class _ScriptedResponse:
    def __init__(self, url: str) -> None:
        self._url = url

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    @property
    def status(self) -> int:
        for suffix, (status, _body) in _ScriptedSession.responses.items():
            if self._url.endswith(suffix) or suffix in self._url:
                return status
        return 404

    async def text(self, encoding="utf-8", errors="replace"):
        for suffix, (_status, body) in _ScriptedSession.responses.items():
            if self._url.endswith(suffix) or suffix in self._url:
                return body
        return ""


class _FakeWarhammer:
    def __init__(self, entries: list[CatalogEntry]) -> None:
        self.entries = entries

    async def list_primarchs(self) -> list[CatalogEntry]:
        return list(self.entries)


class _FakeGenshin:
    def __init__(self, entries: list[CatalogEntry]) -> None:
        self.entries = entries

    async def list_characters(self, *, limit: int = 12, offset: int = 0) -> list[CatalogEntry]:
        return list(self.entries)[offset : offset + limit]


class _FakeImages:
    def __init__(self, urls: dict[str, str | None]) -> None:
        self.urls = urls
        self.calls: list[str] = []

    async def image_url(self, name: str) -> str | None:
        self.calls.append(name)
        return self.urls.get(name)


class _UaTranslator:
    """Deterministic UA blurbs for regression tests (no live LLM)."""

    async def translate(self, text: str, language: str = "uk") -> str:
        if language != "uk":
            return text
        mapping = {
            "Strategic brilliance and the Emperor's Sword.": (
                "Стратегічний геній і Меч Імператора."
            ),
            "Rage given immortal form.": "Лють у безсмертній подобі.",
            "Rage.": "Лють.",
            "Pride.": "Гординя.",
            "Sword.": "Меч.",
            "Furina summary.": "Фуріна — резюме.",
            "Raiden summary.": "Райден — резюме.",
        }
        return mapping.get(text, f"UA:{text}")


def _primarch_entry(
    name: str,
    entity_id: str,
    *,
    summary: str,
    image_url: str | None = None,
    faction: str = "Space Marines",
) -> CatalogEntry:
    return CatalogEntry(
        franchise_id="warhammer40k",
        kind="character",
        entity_id=entity_id,
        name=name,
        summary=summary,
        image_url=image_url,
        source_url=f"https://example.test/{entity_id}",
        attributes={"Faction": faction, "Role": "Monster Epic Hero"},
    )


def _genshin_entry(name: str, entity_id: str, *, image: str) -> CatalogEntry:
    return CatalogEntry(
        franchise_id="genshin",
        kind="character",
        entity_id=entity_id,
        name=name,
        summary=f"{name} summary.",
        image_url=image,
        source_url=f"https://example.test/{entity_id}",
        attributes={"Element": "Hydro"},
    )


def test_parse_catalog_browse_ask_primarchs_and_genshin() -> None:
    assert parse_catalog_browse_ask("Юко дай картинок Примархів") == CatalogBrowseAsk(
        set_id="warhammer40k:primarchs",
        raw_text="дай картинок Примархів",
    )
    assert parse_catalog_browse_ask("Та фото Примархів з Вархамер і їх характери опеши")
    assert parse_catalog_browse_ask("зроби як меню примархів")
    assert looks_like_catalog_browse("меню персонажів геншин")
    genshin = parse_catalog_browse_ask("Юко, меню персонажів Genshin")
    assert genshin is not None and genshin.set_id == "genshin:characters"
    # Live café: «те саме для геншин» after Primarch menu (no «персонаж» word).
    same = parse_catalog_browse_ask("Юко зроби те саме тільки для геншин імпакту")
    assert same is not None and same.set_id == "genshin:characters"
    assert parse_catalog_browse_ask("те саме для genshin") is not None
    assert parse_catalog_browse_ask("меню genshin") is not None
    assert parse_catalog_browse_ask("геншин меню") is not None
    assert parse_catalog_browse_ask("genshin character menu") is not None
    # Live café 22 Dec: parser already accepted these; the group gate did not.
    for phrase in ("Меню для геншин", "меню genshin", "меню для геншин імпакту"):
        parsed = parse_catalog_browse_ask(phrase)
        assert parsed is not None and parsed.set_id == "genshin:characters", phrase
    # Named photo asks must stay on franchise attach, not the roster keyboard.
    assert parse_catalog_browse_ask("Yuko send Albedo photo from genshin") is None
    assert parse_catalog_browse_ask("Є фото Фуріни з геншин?") is None
    assert parse_catalog_browse_ask("опитування хто з Примархів краще") is None
    assert parse_catalog_browse_ask("розкажи про Гіллімана") is None
    assert parse_catalog_browse_ask("новини Steam") is None


def test_primarch_name_keys_cover_wahapedia_spellings() -> None:
    for name in (
        "Roboute Guilliman",
        "Lion El’jonson",
        "Magnus The Red",
        "Angron",
        "Mortarion",
        "Fulgrim",
    ):
        assert _primarch_name_key(name) in PRIMARCH_NAME_KEYS
    assert "vulkan hestan" not in PRIMARCH_NAME_KEYS


def test_localize_faction_ua() -> None:
    assert localize_faction("Space Marines", language="uk") == "Космодесант"
    assert localize_faction("World Eaters", language="uk") == "Ненажерливі"
    assert localize_faction("Space Marines", language="en") == "Space Marines"
    # Wahapedia / live cards may use a curly apostrophe.
    assert localize_faction("Emperor's Children", language="uk") == "Діти Імператора"
    assert localize_faction("Emperor’s Children", language="uk") == "Діти Імператора"


@pytest.mark.asyncio
async def test_warhammer_list_primarchs_filters_datasheets() -> None:
    _ScriptedSession.responses = {
        "/Datasheets.csv": (200, _DATASHEETS),
        "/Factions.csv": (200, _FACTIONS),
        "/Datasheets_models.csv": (200, _MODELS),
    }
    client = Warhammer40kCatalogClient(base_url="https://wahapedia.example/wh40k11ed")
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _ScriptedSession):
        entries = await client.list_primarchs()
    names = {entry.name for entry in entries}
    assert names == {
        "Roboute Guilliman",
        "Lion El’jonson",
        "Magnus The Red",
        "Angron",
        "Mortarion",
        "Fulgrim",
    }
    assert all(entry.image_url is None for entry in entries)
    assert "Vulkan He’stan" not in names
    assert "Leman Russ Battle Tank" not in names
    guilliman = next(entry for entry in entries if "Guilliman" in entry.name)
    assert "Emperor's Sword" in guilliman.summary or "Emperor" in guilliman.summary


@pytest.mark.asyncio
async def test_browse_menu_and_ua_card_with_photo(sessions) -> None:
    pending = PostgresPendingActionRepository(sessions)
    images = _FakeImages(
        {
            "Roboute Guilliman": "https://artwork.40k.gallery/wp-content/uploads/Roboute-Guilliman.jpg",
            "Angron": None,
        }
    )
    warhammer = _FakeWarhammer(
        [
            _primarch_entry(
                "Roboute Guilliman",
                "138",
                summary="Strategic brilliance and the Emperor's Sword.",
                image_url=None,
            ),
            _primarch_entry(
                "Angron",
                "2621",
                summary="Rage given immortal form.",
                image_url=None,
                faction="World Eaters",
            ),
        ]
    )
    service = CatalogBrowseService(
        pending,
        warhammer=warhammer,
        primarch_images=images,  # type: ignore[arg-type]
        translator=_UaTranslator(),  # type: ignore[arg-type]
    )
    screen = await service.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-100,
        thread_id=0,
    )
    assert screen is not None
    assert "Примархи" in screen.text
    assert "Обери ім" in screen.text
    assert len(screen.rows) >= 1
    assert all(button.callback_data for row in screen.rows for button in row)
    # Keyboard-first: names on buttons only — no bullet dump in rich/HTML body.
    assert screen.rich is not None
    assert screen.rich.sections == ()
    assert "Гілліман" not in screen.text
    assert images.calls == ["Roboute Guilliman", "Angron"]

    browse_set = await service.load_set("warhammer40k:primarchs", language="uk")
    assert browse_set is not None
    photo = await service.card_outcome(
        browse_set, index=0, language="uk", chat_id=-100, thread_id=0
    )
    assert photo.photo_url and "artwork.40k.gallery" in photo.photo_url
    assert photo.photo_caption is not None
    assert "Гілліман" in photo.photo_caption
    assert "Фракція: Космодесант" in photo.photo_caption
    assert "Стратегічний геній" in photo.photo_caption
    assert "Monster Epic Hero" not in photo.photo_caption
    assert "Role" not in photo.photo_caption
    assert "Edition" not in photo.photo_caption
    assert "Loadout" not in photo.photo_caption
    assert "Emperor's Sword" not in photo.photo_caption
    assert photo.post is not None
    labels = [button.text for row in photo.post.rows for button in row]
    assert "Далі" in labels
    assert "Меню" in labels
    # Photo card prefers REPLACE editMessageMedia — no duplicate edit screen.
    assert photo.edit is None
    assert photo.present.value == "replace"

    plain = await service.card_outcome(
        browse_set, index=1, language="uk", chat_id=-100, thread_id=0
    )
    assert plain.photo_url is None
    assert plain.edit is not None
    assert plain.present.value == "replace"
    assert "Анґрон" in plain.edit.text or "Ангрон" in plain.edit.text
    assert "Фракція: Ненажерливі" in plain.edit.text
    assert "Лють у безсмертній подобі" in plain.edit.text
    assert "Прямого зображення" in plain.edit.text
    assert "Monster Epic Hero" not in plain.edit.text


@pytest.mark.asyncio
async def test_browse_next_and_menu_callbacks(sessions) -> None:
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    warhammer = _FakeWarhammer(
        [
            _primarch_entry("Angron", "1", summary="Rage.", image_url="https://example.test/a.png"),
            _primarch_entry("Fulgrim", "2", summary="Pride.", image_url="https://example.test/f.png"),
        ]
    )
    browse = CatalogBrowseService(
        pending,
        warhammer=warhammer,
        primarch_images=_FakeImages({}),  # type: ignore[arg-type]
        translator=_UaTranslator(),  # type: ignore[arg-type]
    )
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        catalog_browse=browse,
    )
    screen = await browse.screen_for_ask(
        CatalogBrowseAsk(set_id="warhammer40k:primarchs"),
        language="uk",
        chat_id=-55,
    )
    assert screen is not None
    first = screen.rows[0][0]
    picked = await callbacks.handle(first.callback_data, actor_id=1, chat_id=-55)
    assert picked.photo_url == "https://example.test/a.png"
    assert picked.post is not None
    assert picked.edit is None
    assert picked.present.value == "replace"
    # Warm Далі (and wrap-around prev) into ImageDiskCache after deliver.
    assert picked.prefetch_urls == ("https://example.test/f.png",)
    next_btn = picked.post.rows[0][0]
    nxt = await callbacks.handle(next_btn.callback_data, actor_id=1, chat_id=-55)
    assert nxt.photo_url == "https://example.test/f.png"
    assert nxt.present.value == "replace"
    assert nxt.prefetch_urls == ("https://example.test/a.png",)
    menu_btn = nxt.post.rows[0][1] if nxt.post else None
    assert menu_btn is not None
    menu = await callbacks.handle(menu_btn.callback_data, actor_id=1, chat_id=-55)
    assert menu.edit is not None
    assert menu.present.value == "replace"
    assert "Примархи" in menu.edit.text
    assert menu.edit.rich is not None
    assert menu.edit.rich.sections == ()


@pytest.mark.asyncio
async def test_genshin_character_menu_has_photos(sessions) -> None:
    pending = PostgresPendingActionRepository(sessions)
    genshin = _FakeGenshin(
        [
            _genshin_entry("Furina", "10000089", image="https://example.test/furina.png"),
            _genshin_entry("Raiden", "10000052", image="https://example.test/raiden.png"),
        ]
    )
    service = CatalogBrowseService(
        pending,
        genshin=genshin,
        primarch_images=_FakeImages({}),  # type: ignore[arg-type]
        translator=_UaTranslator(),  # type: ignore[arg-type]
    )
    screen = await service.screen_for_ask(
        text="меню персонажів геншин",
        language="uk",
        chat_id=-1,
    )
    assert screen is not None
    assert "Genshin" in screen.text
    browse_set = await service.load_set("genshin:characters", language="uk")
    assert browse_set is not None
    card = await service.card_outcome(
        browse_set, index=0, language="uk", chat_id=-1, thread_id=0
    )
    assert card.photo_url and "furina" in card.photo_url
    assert card.prefetch_urls == ("https://example.test/raiden.png",)


@pytest.mark.asyncio
async def test_adjacent_image_urls_skips_duplicates_and_singletons() -> None:
    from yuko.domain.catalog_browse import CatalogCard
    from yuko.services.catalog_browse import _adjacent_image_urls

    alone = (CatalogCard(key="a", title="A", blurb="", image_url="https://x/a.png"),)
    assert _adjacent_image_urls(alone, 0) == ()

    same = (
        CatalogCard(key="a", title="A", blurb="", image_url="https://x/same.png"),
        CatalogCard(key="b", title="B", blurb="", image_url="https://x/same.png"),
    )
    assert _adjacent_image_urls(same, 0) == ()

    trio = (
        CatalogCard(key="a", title="A", blurb="", image_url="https://x/a.png"),
        CatalogCard(key="b", title="B", blurb="", image_url="https://x/b.png"),
        CatalogCard(key="c", title="C", blurb="", image_url=None),
    )
    assert _adjacent_image_urls(trio, 0) == ("https://x/b.png",)
    assert _adjacent_image_urls(trio, 1) == ("https://x/a.png",)


@pytest.mark.asyncio
async def test_turn_routes_primarch_menu_without_llm_reply(sessions) -> None:
    pending_entries = [
        _primarch_entry("Roboute Guilliman", "138", summary="Sword.", image_url=None),
    ]
    browse = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        warhammer=_FakeWarhammer(pending_entries),
        primarch_images=_FakeImages({}),  # type: ignore[arg-type]
        translator=_UaTranslator(),  # type: ignore[arg-type]
    )
    turns, reply, intent, vibe = await build_turns(sessions)
    turns._catalog_browse = browse
    intent.intent = "game_search"
    intent.query = "примархів"
    result = await turns.handle(
        turn(text="Юко, дай картинок Примархів як меню", language_code="uk")
    )
    assert result.kind == "reply"
    assert result.screen is not None
    assert "Примархи" in result.messages[0].text
    assert "Обери ім" in result.messages[0].text
    # Menu-first: no English datasheet dump and no LLM reply.
    assert "Monster Epic Hero" not in result.messages[0].text
    assert "Emperor's Sword" not in result.messages[0].text
    assert reply.calls == 0
    assert intent.calls == 0
    assert vibe.calls == 0
    assert "catalog_browse" in result.steps
    assert "recall" not in result.steps


@pytest.mark.asyncio
async def test_turn_routes_genshin_same_as_menu_without_llm_reply(sessions) -> None:
    genshin = _FakeGenshin(
        [
            _genshin_entry("Furina", "10000089", image="https://example.test/furina.png"),
            _genshin_entry("Raiden", "10000052", image="https://example.test/raiden.png"),
        ]
    )
    browse = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        genshin=genshin,
        primarch_images=_FakeImages({}),  # type: ignore[arg-type]
        translator=_UaTranslator(),  # type: ignore[arg-type]
    )
    turns, reply, intent, vibe = await build_turns(sessions)
    turns._catalog_browse = browse
    intent.intent = "game_search"
    intent.query = "genshin"
    result = await turns.handle(
        turn(
            text="Юко зроби те саме тільки для геншин імпакту",
            language_code="uk",
        )
    )
    assert result.kind == "reply"
    assert result.screen is not None
    assert "Genshin" in result.messages[0].text
    assert "Обери ім" in result.messages[0].text
    assert reply.calls == 0
    assert intent.calls == 0
    assert vibe.calls == 0

    unnamed = await turns.handle(
        turn(
            chat_id=-5530821534,
            chat_type="group",
            text="Меню для геншин",
            language_code="uk",
            telegram_message_id=11,
        )
    )
    assert unnamed.kind == "reply"
    assert unnamed.screen is not None
    assert "Genshin" in unnamed.messages[0].text
    assert reply.calls == 0
    assert intent.calls == 0
    assert vibe.calls == 0
    assert "recall" not in unnamed.steps
    assert "classify_vibe" not in unnamed.steps
    assert "route_intent" not in unnamed.steps
    # Pick → photo card with Далі/Меню, still no freeform LLM list.
    browse_set = await browse.load_set("genshin:characters", language="uk")
    assert browse_set is not None
    card = await browse.card_outcome(
        browse_set, index=0, language="uk", chat_id=-1, thread_id=0
    )
    assert card.photo_url and "furina" in card.photo_url
    labels = [button.text for row in (card.post.rows if card.post else ()) for button in row]
    assert "Далі" in labels
    assert "Меню" in labels


@pytest.mark.asyncio
async def test_named_catalog_menu_opens_without_model_calls(sessions) -> None:
    genshin = _FakeGenshin(
        [
            _genshin_entry("Furina", "10000089", image="https://example.test/furina.png"),
            _genshin_entry("Raiden", "10000052", image="https://example.test/raiden.png"),
        ]
    )
    browse = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        genshin=genshin,
        primarch_images=_FakeImages({}),  # type: ignore[arg-type]
        translator=_UaTranslator(),  # type: ignore[arg-type]
    )
    turns, reply, intent, vibe = await build_turns(sessions)
    turns._catalog_browse = browse
    result = await turns.handle(
        turn(
            chat_id=-5530821534,
            chat_type="group",
            text="Меню для геншин",
            language_code="uk",
        )
    )
    assert result.kind == "reply"
    assert result.screen is not None
    assert "Genshin" in result.messages[0].text
    assert "Обери ім" in result.messages[0].text
    assert reply.calls == 0
    assert intent.calls == 0
    assert vibe.calls == 0
    assert "catalog_browse" in result.steps
    assert "recall" not in result.steps
    assert "classify_vibe" not in result.steps
    assert "route_intent" not in result.steps
    assert "respond" not in result.steps


@pytest.mark.asyncio
async def test_normal_chat_ask_still_uses_the_model(sessions) -> None:
    turns, reply, intent, vibe = await build_turns(sessions)
    result = await turns.handle(turn(text="Юко, привіт", language_code="uk"))
    assert result.kind == "reply"
    assert reply.calls == 1
    assert intent.calls == 1
    assert vibe.calls == 1
    assert "recall" in result.steps
    assert "classify_vibe" in result.steps
    assert "route_intent" in result.steps
    assert "respond" in result.steps


@pytest.mark.asyncio
async def test_catalog_browse_empty_set_stays_honest(sessions) -> None:
    browse = CatalogBrowseService(
        PostgresPendingActionRepository(sessions),
        genshin=_FakeGenshin([]),
        primarch_images=_FakeImages({}),  # type: ignore[arg-type]
        translator=_UaTranslator(),  # type: ignore[arg-type]
    )
    turns, reply, intent, vibe = await build_turns(sessions)
    turns._catalog_browse = browse
    result = await turns.handle(
        turn(
            chat_id=-5530821534,
            chat_type="group",
            text="Меню для геншин",
            language_code="uk",
        )
    )
    assert result.kind == "reply"
    assert result.messages[0].text == "Не зібрала набір для меню зараз. Спробуй пізніше."
    assert result.screen is not None
    assert reply.calls == 0
    assert intent.calls == 0
    assert vibe.calls == 0


@pytest.mark.asyncio
async def test_named_catalog_character_miss_stays_honest(sessions) -> None:
    catalog = FakeGenshinCatalog(miss=True)
    turns, reply, intent, vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="game_search", query="Nobody"),
        reply=FakeReply(ReplyDraft(text="Не знайшла.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Yuko genshin who is Nobody?")
    )
    assert result.kind == "reply"
    assert "returned nothing" in reply.last_user_text
    assert reply.calls == 1
    assert intent.calls == 1
    assert vibe.calls == 1


@pytest.mark.asyncio
async def test_gallery40k_image_client_picks_exact_title() -> None:
    class _Session:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def get(self, url, **_kwargs):
            return _Resp()

    class _Resp:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self, content_type=None):
            return [
                {
                    "title": {"rendered": "Guilliman vs Angron"},
                    "source_url": "https://artwork.40k.gallery/Guilliman-vs-Angron.jpg",
                },
                {
                    "title": {"rendered": "Roboute Guilliman"},
                    "source_url": "https://artwork.40k.gallery/Roboute-Guilliman.jpg",
                },
            ]

    client = Gallery40kImageClient(api_base="https://40k.gallery/wp-json/wp/v2")
    with patch("yuko.integrations.gallery40k.aiohttp.ClientSession", _Session):
        url = await client.image_url("Roboute Guilliman")
    assert url == "https://artwork.40k.gallery/Roboute-Guilliman.jpg"


@pytest.mark.asyncio
async def test_fandom_image_client_reads_thumbnail() -> None:
    class _Session:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        def get(self, url, **_kwargs):
            return _Resp()

    class _Resp:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self, content_type=None):
            return {
                "query": {
                    "pages": {
                        "1": {
                            "title": "Roboute Guilliman",
                            "thumbnail": {
                                "source": "https://static.wikia.nocookie.net/warhammer40k/images/g.png"
                            },
                        }
                    }
                }
            }

    client = FandomPageImageClient(api_url="https://fandom.example/api.php")
    with patch("yuko.integrations.fandom_images.aiohttp.ClientSession", _Session):
        url = await client.image_url("Roboute Guilliman")
    assert url and url.endswith("g.png")


def test_parse_wahapedia_csv_smoke() -> None:
    rows = parse_wahapedia_csv(_DATASHEETS)
    assert any(row.get("name") == "Roboute Guilliman" for row in rows)
