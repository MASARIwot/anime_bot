"""UA Cyrillic → Latin franchise name resolution (Genshin café traffic)."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from yuko.integrations.catalog_names import (
    CatalogNameResolver,
    best_precise_catalog_index,
    default_cafe_display_names,
    default_genshin_name_resolver,
    default_starrail_name_resolver,
    default_steam_name_resolver,
    default_warhammer40k_name_resolver,
    normalize_name_key,
    title_case_cafe,
    title_case_latin,
    transliterate_cyrillic,
    uk_nominative_guesses,
)
from yuko.i18n.en import MENU_PRICE_CURRENCY as EN_MENU_PRICE_CURRENCY
from yuko.i18n.uk import MENU_PRICE_CURRENCY as UK_MENU_PRICE_CURRENCY
from yuko.integrations.franchise import slugify_entity
from yuko.integrations.genshin import GenshinCatalogClient


def test_normalize_and_title_case() -> None:
    assert normalize_name_key("Ху Тао") == "хутао"
    assert normalize_name_key("hu-tao") == "hutao"
    assert title_case_latin("hu tao") == "Hu Tao"
    assert title_case_latin("ALBEDO") == "Albedo"


def test_transliterate_albedo_and_raiden() -> None:
    assert transliterate_cyrillic("Альбедо") == "Albedo"
    assert transliterate_cyrillic("альбедо") == "albedo"
    # UA «и» → y, so bare translit is Rayden; alias map supplies Raiden for search.
    assert transliterate_cyrillic("Райден") == "Rayden"
    assert default_genshin_name_resolver().alias("Райден") == "Raiden"
    assert transliterate_cyrillic("Albedo") is None


def test_genshin_aliases_ua_cafe_names() -> None:
    resolver = default_genshin_name_resolver()
    assert resolver.alias("Альбедо") == "Albedo"
    assert resolver.alias("ху тао") == "Hu Tao"
    assert resolver.alias("ХуТао") == "Hu Tao"
    assert resolver.alias("Чжун Лі") == "Zhongli"
    assert resolver.alias("Фуріна") == "Furina"
    assert resolver.alias("Фуріни") == "Furina"
    assert resolver.alias("Дех'я") == "Dehya"
    assert resolver.alias("Дех'ї") == "Dehya"
    assert resolver.alias("Дех'ю") == "Dehya"
    assert resolver.alias("nobody") is None


def test_ua_genitive_and_cases_alias_to_nominative() -> None:
    resolver = default_genshin_name_resolver()
    assert uk_nominative_guesses("Фуріни") == ("Фуріна",)
    assert resolver.alias("Фуріни") == "Furina"
    assert resolver.alias("Фурины") == "Furina"
    assert resolver.alias("Фуріну") == "Furina"
    assert resolver.alias("Нахіди") == "Nahida"
    assert resolver.alias("Аяки") == "Ayaka"
    assert resolver.alias("Розарії") == "Rosaria"
    assert resolver.alias("Навії") == "Navia"
    assert resolver.alias("Клоринди") == "Clorinde"
    assert resolver.alias("Ділюка") == "Diluc"
    assert resolver.alias("Райдена") == "Raiden"
    # Indeclinable / already-nominative forms stay on the exact alias.
    assert resolver.alias("Альбедо") == "Albedo"
    assert resolver.alias("Клі") == "Klee"
    assert resolver.latin_query("Фуріни") == "Furina"
    assert resolver.candidates("Фуріни")[0] == "Furina"
    assert resolver.candidates("Фуріна")[0] == "Furina"


def test_candidates_prefer_latin_alias_before_cyrillic() -> None:
    resolver = default_genshin_name_resolver()
    forms = resolver.candidates("Альбедо")
    assert forms[0] == "Albedo"
    assert "Альбедо" in forms
    assert resolver.latin_query("Альбедо") == "Albedo"
    assert resolver.latin_query("ху тао") == "Hu Tao"
    # Hu Tao: translit alone is enough once alias maps; slugify must not be empty.
    assert slugify_entity(resolver.latin_query("Ху Тао")) == "hu-tao"
    assert slugify_entity("Ху Тао") == ""


def test_custom_resolver_aliases_only() -> None:
    resolver = CatalogNameResolver({"тестовий": "Test Hero"})
    assert resolver.candidates("тестовий")[0] == "Test Hero"
    assert resolver.alias_count == 1


def test_bot_name_is_not_a_yukong_alias() -> None:
    resolver = default_starrail_name_resolver()
    for query in ("юко", "Юко", "Yuko", "yuko", "Аналіз юко", "Аналіз Юко"):
        assert resolver.alias(query) is None
        forms = {form.casefold() for form in resolver.candidates(query)}
        assert "yukong" not in forms
    assert resolver.alias("юйкун") == "Yukong"
    assert resolver.alias("юкун") == "Yukong"
    assert resolver.alias("Юйкун,") == "Yukong"
    assert resolver.candidates("Yukong")[0] == "Yukong"


def test_precise_catalog_index_rejects_bot_name_substring() -> None:
    names = ["yukong", "kafka", "raiden shogun"]
    compact = ["yukong", "kafka", "raidenshogun"]
    for query in ("yuko", "юко", "аналіз юко"):
        needle = query.casefold()
        compact_q = "".join(ch for ch in needle if ch.isalnum())
        assert best_precise_catalog_index(needle, compact_q, names, compact) is None
    assert best_precise_catalog_index("yukong", "yukong", names, compact) == 0
    assert best_precise_catalog_index("raiden", "raiden", names, compact) == 2
    assert best_precise_catalog_index("please yukong now", "pleaseyukongnow", names, compact) == 0
    assert best_precise_catalog_index("yukong's", "yukongs", names, compact) == 0
    assert best_precise_catalog_index("yukong,", "yukong", names, compact) == 0
    assert best_precise_catalog_index("yuko's", "yukos", names, compact) is None
    assert best_precise_catalog_index("yukong's photo", "yukongsphoto", names, compact) == 0
    assert best_precise_catalog_index("please yukong's now", "pleaseyukongsnow", names, compact) == 0
    assert best_precise_catalog_index("kafka's splash", "kafkassplash", names, compact) == 1
    assert best_precise_catalog_index("yuko's photo", "yukosphoto", names, compact) is None
    apostrophe_names = ["lion el’jonson", "vulkan he’stan"]
    apostrophe_compact = ["lioneljonson", "vulkanhestan"]
    assert best_precise_catalog_index("eljonson", "eljonson", apostrophe_names, apostrophe_compact) == 0
    assert best_precise_catalog_index("el’jonson", "eljonson", apostrophe_names, apostrophe_compact) == 0
    assert best_precise_catalog_index("hestan", "hestan", apostrophe_names, apostrophe_compact) == 1
    weapon_names = ["alley hunter", "hunter's bow", "fang of the mountain king", "king's squire"]
    weapon_compact = ["alleyhunter", "huntersbow", "fangofthemountainking", "kingssquire"]
    assert best_precise_catalog_index("hunter", "hunter", weapon_names, weapon_compact) == 0
    assert best_precise_catalog_index("hunter's bow", "huntersbow", weapon_names, weapon_compact) == 1
    assert best_precise_catalog_index("king", "king", weapon_names, weapon_compact) == 2
    assert best_precise_catalog_index("king's", "kings", weapon_names, weapon_compact) == 3


def test_cafe_display_names_for_captions() -> None:
    assert title_case_cafe("фуріна") == "Фуріна"
    assert title_case_cafe("елден рінг") == "Елден Рінг"
    genshin = default_genshin_name_resolver()
    assert genshin.alias("Фуріна") == "Furina"
    assert genshin.cafe_name("Furina") == "Фуріна"
    assert genshin.cafe_name("Albedo") == "Альбедо"
    assert genshin.cafe_name("Raiden Shogun", allow_partial=True) == "Райден"
    assert genshin.cafe_name("Hu Tao") == "Ху Тао"
    starrail = default_starrail_name_resolver()
    assert starrail.cafe_name("Kafka") == "Кафка"
    assert starrail.cafe_name("Firefly") == "Світлячок"
    warhammer = default_warhammer40k_name_resolver()
    assert warhammer.cafe_name("Guilliman") == "Гілліман"
    assert warhammer.cafe_name("Roboute Guilliman", allow_partial=True) == "Гілліман"
    assert warhammer.cafe_name("Captain Titus", allow_partial=True) == "Тітус"
    steam = default_steam_name_resolver()
    assert steam.cafe_name("ELDEN RING") == "Елден Рінг"
    assert steam.cafe_name("Cyberpunk 2077") == "Кіберпанк 2077"
    assert steam.cafe_name("ELDEN RING NIGHTREIGN") is None
    display = default_cafe_display_names()
    assert display.caption_name("Furina", language="uk", source="genshin") == "Фуріна"
    assert display.caption_name("Furina", language="en", source="genshin") == "Furina"
    assert display.caption_name("ELDEN RING", language="uk", source="steam") == "Елден Рінг"
    assert display.caption_name("Hades", language="uk", source="steam") == "Hades"
    assert display.caption_name("Відьмак 3: Дикий гін — Перевидання", language="uk", source="steam") == (
        "Відьмак 3: Дикий гін — Перевидання"
    )
    assert display.caption_name("Mushishi", language="uk") == "Mushishi"


def test_cafe_menu_currency_stays_uah() -> None:
    assert UK_MENU_PRICE_CURRENCY == "UAH"
    assert EN_MENU_PRICE_CURRENCY == "UAH"


class _ScriptedSession:
    responses: dict[str, tuple[int, object]] = {}
    heads: dict[str, tuple[int, dict[str, str]]] = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url: str, **_kwargs):
        return _ScriptedResponse(url, self.responses)

    def head(self, url: str, allow_redirects: bool = True, **_kwargs):
        return _ScriptedHead(url, self.heads)


class _ScriptedResponse:
    def __init__(self, url: str, responses: dict[str, tuple[int, object]]) -> None:
        self._url = url
        self._responses = responses

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    @property
    def status(self) -> int:
        for key, (status, _payload) in self._responses.items():
            if key in self._url:
                return status
        return 404

    async def json(self, content_type=None):
        for key, (_status, payload) in self._responses.items():
            if key in self._url:
                return payload
        return {"error": "not found"}


class _ScriptedHead:
    def __init__(self, url: str, heads: dict[str, tuple[int, dict[str, str]]]) -> None:
        self._url = url
        self._heads = heads

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    @property
    def status(self) -> int:
        return 200 if self._url.endswith(".png") else 404

    @property
    def headers(self) -> dict[str, str]:
        return {"Content-Type": "image/png", "Content-Length": "1200"}


def _index(*rows: dict) -> dict:
    return {"response": 200, "data": {"items": {str(row["id"]): row for row in rows}}}


@pytest.mark.asyncio
async def test_genshin_search_cyrillic_albedo() -> None:
    albedo = {
        "id": 10000038,
        "name": "Albedo",
        "element": "Rock",
        "weaponType": "WEAPON_SWORD_ONE_HAND",
        "region": "MONDSTADT",
        "rank": 5,
        "icon": "UI_AvatarIcon_Albedo",
    }
    _ScriptedSession.responses = {
            "/avatar/10000038": (
                200,
                {
                    "response": 200,
                    "data": {**albedo, "fetter": {"title": "Kreideprinz", "detail": "Chief Alchemist."}},
                },
            ),
        "/avatar": (200, _index(albedo)),
    }
    client = GenshinCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/assets/UI",
    )
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Альбедо")
    assert entry is not None
    assert entry.name == "Albedo"
    assert entry.entity_id == "10000038"
    assert entry.attribute("Element") == "Geo"


@pytest.mark.asyncio
async def test_genshin_search_cyrillic_hu_tao() -> None:
    hutao = {
        "id": 10000046,
        "name": "Hu Tao",
        "element": "Fire",
        "weaponType": "WEAPON_POLE",
        "region": "LIYUE",
        "rank": 5,
        "icon": "UI_AvatarIcon_Hutao",
    }
    _ScriptedSession.responses = {
            "/avatar/10000046": (
                200,
                {
                    "response": 200,
                    "data": {**hutao, "fetter": {"title": "Fragrance in Thaw"}},
                },
            ),
        "/avatar": (200, _index(hutao)),
    }
    client = GenshinCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/assets/UI",
    )
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Ху Тао")
    assert entry is not None
    assert entry.name == "Hu Tao"
    assert entry.entity_id == "10000046"


@pytest.mark.asyncio
async def test_genshin_search_cyrillic_raiden_and_furina() -> None:
    raiden = {
        "id": 10000052,
        "name": "Raiden Shogun",
        "element": "Electric",
        "weaponType": "WEAPON_POLE",
        "region": "INAZUMA",
        "rank": 5,
        "icon": "UI_AvatarIcon_Shougun",
    }
    furina = {
        "id": 10000089,
        "name": "Furina",
        "element": "Water",
        "weaponType": "WEAPON_SWORD_ONE_HAND",
        "region": "FONTAINE",
        "rank": 5,
        "icon": "UI_AvatarIcon_Furina",
    }
    _ScriptedSession.responses = {
            "/avatar/10000052": (200, {"response": 200, "data": {**raiden, "fetter": {"title": "Plane of Euthymia"}}}),
            "/avatar/10000089": (200, {"response": 200, "data": {**furina, "fetter": {"title": "Endless Solo of Solitude"}}}),
        "/avatar": (200, _index(raiden, furina)),
    }
    client = GenshinCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/assets/UI",
    )
    with patch("yuko.integrations.genshin.aiohttp.ClientSession", _ScriptedSession):
        raiden_hit = await client.search("Райден")
        furina_hit = await client.search("Фуріна")
        furina_genitive = await client.search("Фуріни")
    assert raiden_hit is not None
    assert raiden_hit.name == "Raiden Shogun"
    assert furina_hit is not None
    assert furina_hit.name == "Furina"
    assert furina_genitive is not None
    assert furina_genitive.name == "Furina"
    assert furina_genitive.image_url == "https://yatta.test/assets/UI/UI_Gacha_AvatarImg_Furina.png"
