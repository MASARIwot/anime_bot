from __future__ import annotations

import asyncio
from unittest.mock import patch

import aiohttp
import pytest

from tests.yuko.fakes import FakeIntent, FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft
from yuko.integrations.catalog_names import default_warhammer40k_name_resolver
from yuko.integrations.franchise import CatalogRegistry, extract_catalog_query
from yuko.integrations.warhammer40k import (
    MATCH_KEYWORDS,
    Warhammer40kCatalogClient,
    _best_index_match,
    fold_catalog_name,
    parse_wahapedia_csv,
    strip_html,
)
from yuko.repositories.users import PostgresUserRepository

_DATASHEETS = """id|name|faction_id|source_id|legend|role|loadout|transport|virtual|is_support|leader_head|leader_footer|damaged_w|damaged_description|link|
000000138|Roboute Guilliman|SM|000000139|In one of Guilliman's hands blazes the burning Emperor's Sword.|Monster Epic Hero|<b>This model is equipped with:</b> 1 Emperor's Sword.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/space-marines/Roboute-Guilliman|
000002622|Khârn The Betrayer|WE|000000210|Khârn is a raging storm of slaughter.|Infantry Epic Hero|plasma pistol; Gorechild.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/world-eaters/Kh-rn-The-Betrayer|
000001157|Intercessor Squad|SM|000000139|Intercessor Squads lay down punishing fire.|Battleline|Bolt Rifle.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/space-marines/Intercessor-Squad|
000001158|Heavy Intercessor Squad|SM|000000139|Heavy intercessors hold ground.|Battleline|Heavy bolt rifle.| |false|false||||https://wahapedia.ru/wh40k11ed/factions/space-marines/Heavy-Intercessor-Squad|
000009999|Ghost Datasheet|SM|000000139|Should be skipped.|Infantry|| |true|false||||https://wahapedia.ru/wh40k11ed/factions/space-marines/Ghost|
"""

_FACTIONS = """id|name|link|
SM|Space Marines|https://wahapedia.ru/wh40k11ed/factions/space-marines|
WE|World Eaters|https://wahapedia.ru/wh40k11ed/factions/world-eaters|
"""

_MODELS = """datasheet_id|line|name|M|T|Sv|inv_sv|inv_sv_descr|W|Ld|OC|base_size|base_size_descr|
000000138|1|Roboute Guilliman|8"|10|2+|4||16|5+|4|60mm||
000002622|1|Khârn The Betrayer|8"|5|3+| | |6|6+|1|40mm||
000001157|1|Intercessor|6"|4|3+| | |2|6+|2|32mm||
"""


class _SlowSession:
    def __init__(self, *args, **kwargs) -> None:
        self.timeout = kwargs.get("timeout") or aiohttp.ClientTimeout()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url, **_kwargs):
        return _SlowResponse(self.timeout)


class _SlowResponse:
    def __init__(self, timeout: aiohttp.ClientTimeout) -> None:
        self._timeout = timeout

    async def __aenter__(self):
        delay = float(self._timeout.total or 30)
        await asyncio.sleep(delay + 0.05)
        raise aiohttp.ServerTimeoutError("slow wahapedia")

    async def __aexit__(self, *args):
        return False


class _ScriptedSession:
    """Return canned CSV text by URL suffix."""

    responses: dict[str, tuple[int, str]] = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url: str, **_kwargs):
        return _ScriptedResponse(url, self.responses)


class _ScriptedResponse:
    def __init__(self, url: str, responses: dict[str, tuple[int, str]]) -> None:
        self._url = url
        self._responses = responses

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def _hit(self) -> tuple[int, str]:
        # Prefer the longest matching suffix so /Datasheets.csv does not steal
        # /Datasheets_models.csv.
        best: tuple[int, str] | None = None
        best_len = -1
        for key, payload in self._responses.items():
            if key in self._url and len(key) > best_len:
                best = payload
                best_len = len(key)
        return best if best is not None else (404, "")

    @property
    def status(self) -> int:
        return self._hit()[0]

    async def text(self, encoding=None, errors=None):
        return self._hit()[1]


def _catalog_responses() -> dict[str, tuple[int, str]]:
    return {
        "/Datasheets.csv": (200, _DATASHEETS),
        "/Factions.csv": (200, _FACTIONS),
        "/Datasheets_models.csv": (200, _MODELS),
    }


def test_parse_and_fold_wahapedia_helpers() -> None:
    rows = parse_wahapedia_csv(_FACTIONS)
    assert rows[0]["id"] == "SM"
    assert rows[0]["name"] == "Space Marines"
    assert fold_catalog_name("Khârn") == "kharn"
    assert strip_html("<b>This model is equipped with:</b> 1 Bolt Rifle.") == (
        "This model is equipped with: 1 Bolt Rifle."
    )
    assert (
        extract_catalog_query(
            "Yuko who is Guilliman in Warhammer 40k?",
            franchise_keywords=MATCH_KEYWORDS,
        )
        == "guilliman"
    )


def test_warhammer_matches_franchise_keywords() -> None:
    client = Warhammer40kCatalogClient()
    assert client.matches("любиш warhammer 40k?")
    assert client.matches("варгамер скрін")
    assert not client.matches("просто матча в кафе")


def test_ua_40k_aliases_and_genitive() -> None:
    resolver = default_warhammer40k_name_resolver()
    assert resolver.alias("Гілліман") == "Guilliman"
    assert resolver.alias("Гіллімана") == "Guilliman"
    assert resolver.alias("Ґілліман") == "Guilliman"
    assert resolver.alias("Абаддона") == "Abaddon"
    assert resolver.alias("Кхарна") == "Kharn"
    assert resolver.latin_query("Гіллімана") == "Guilliman"
    assert resolver.candidates("Гіллімана")[0] == "Guilliman"


@pytest.mark.asyncio
async def test_warhammer_fail_fast_does_not_block_for_minutes() -> None:
    client = Warhammer40kCatalogClient(
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _SlowSession):
        result = await client.search("Guilliman")
    elapsed = asyncio.get_running_loop().time() - started
    assert result is None
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_warhammer_search_guilliman_kharn_and_unit() -> None:
    _ScriptedSession.responses = _catalog_responses()
    client = Warhammer40kCatalogClient(base_url="https://wahapedia.test/wh40k11ed")
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _ScriptedSession):
        guilliman = await client.search("Guilliman")
        kharn = await client.search("Kharn")
        squad = await client.search("Intercessor Squad")
        ghost = await client.search("Ghost Datasheet")
    assert guilliman is not None
    assert guilliman.name == "Roboute Guilliman"
    assert guilliman.kind == "character"
    assert guilliman.entity_id == "000000138"
    assert guilliman.attribute("Faction") == "Space Marines"
    assert guilliman.attribute("T") == "10"
    assert guilliman.attribute("W") == "16"
    assert guilliman.image_url is None
    assert "Emperor's Sword" in guilliman.summary
    assert kharn is not None
    assert kharn.name == "Khârn The Betrayer"
    assert squad is not None
    assert squad.name == "Intercessor Squad"
    assert squad.kind == "unit"
    assert ghost is None
    assert "Wahapedia" in client.format_context(guilliman)
    assert "No direct image URL" not in client.format_context(guilliman)


@pytest.mark.asyncio
async def test_warhammer_cyrillic_and_genitive_hit() -> None:
    _ScriptedSession.responses = _catalog_responses()
    client = Warhammer40kCatalogClient(base_url="https://wahapedia.test/wh40k11ed")
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _ScriptedSession):
        nominative = await client.search("Гілліман")
        genitive = await client.search("Гіллімана")
        kharn = await client.search("Кхарн")
    assert nominative is not None
    assert nominative.name == "Roboute Guilliman"
    assert genitive is not None
    assert genitive.name == "Roboute Guilliman"
    assert kharn is not None
    assert kharn.name == "Khârn The Betrayer"


def test_warhammer_index_does_not_treat_yuko_as_yukong() -> None:
    index = [
        {"id": "000008888", "name": "Yukong"},
        {"id": "000000138", "name": "Roboute Guilliman"},
    ]
    for query in ("юко", "Юко", "Yuko", "yuko", "Аналіз юко", "Аналіз Юко"):
        assert _best_index_match(query, index) is None
    yukong = _best_index_match("Yukong", index)
    assert yukong is not None
    assert yukong["name"] == "Yukong"
    guilliman = _best_index_match("Guilliman", index)
    assert guilliman is not None
    assert guilliman["name"] == "Roboute Guilliman"


def test_warhammer_apostrophe_surnames_still_match() -> None:
    index = [
        {"id": "000002682", "name": "Lion El’jonson"},
        {"id": "000002683", "name": "Vulkan He’stan"},
    ]
    for query in ("Eljonson", "El’Jonson", "El'Jonson"):
        hit = _best_index_match(query, index)
        assert hit is not None
        assert hit["name"] == "Lion El’jonson"
    for query in ("Hestan", "He’stan"):
        hit = _best_index_match(query, index)
        assert hit is not None
        assert hit["name"] == "Vulkan He’stan"


@pytest.mark.asyncio
async def test_warhammer_search_yuko_is_not_yukong() -> None:
    datasheets = (
        _DATASHEETS
        + "000008888|Yukong|SM|000000139|A synthetic substring foil.|Infantry|| |false|false||||https://wahapedia.test/Yukong|\n"
    )
    _ScriptedSession.responses = {
        "/Datasheets.csv": (200, datasheets),
        "/Factions.csv": (200, _FACTIONS),
        "/Datasheets_models.csv": (200, _MODELS),
    }
    client = Warhammer40kCatalogClient(base_url="https://wahapedia.test/wh40k11ed")
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _ScriptedSession):
        for query in ("юко", "Юко", "Yuko", "Аналіз юко"):
            assert await client.search(query) is None
        yukong = await client.search("Yukong")
        guilliman = await client.search("Guilliman")
    assert yukong is not None and yukong.name == "Yukong"
    assert guilliman is not None and guilliman.name == "Roboute Guilliman"


@pytest.mark.asyncio
async def test_warhammer_honest_miss_does_not_invent_hit() -> None:
    _ScriptedSession.responses = _catalog_responses()
    client = Warhammer40kCatalogClient(base_url="https://wahapedia.test/wh40k11ed")
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _ScriptedSession):
        assert await client.search("NobodyMcGuffin999") is None
        # Ambiguous token must not pick one Intercessor datasheet at random.
        assert await client.search("Intercessor") is None


@pytest.mark.asyncio
async def test_warhammer_still_hits_when_models_csv_missing() -> None:
    _ScriptedSession.responses = {
        "/Datasheets.csv": (200, _DATASHEETS),
        "/Factions.csv": (200, _FACTIONS),
        "/Datasheets_models.csv": (404, ""),
    }
    client = Warhammer40kCatalogClient(base_url="https://wahapedia.test/wh40k11ed")
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Guilliman")
    assert entry is not None
    assert entry.name == "Roboute Guilliman"
    assert entry.attribute("Faction") == "Space Marines"
    assert entry.attribute("T") == ""


@pytest.mark.asyncio
async def test_catalog_registry_prefers_warhammer_when_text_matches() -> None:
    _ScriptedSession.responses = _catalog_responses()
    warhammer = Warhammer40kCatalogClient(base_url="https://wahapedia.test/wh40k11ed")
    registry = CatalogRegistry((warhammer,))
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _ScriptedSession):
        hit = await registry.search("Guilliman", text_hint="хто такий Гілліман у warhammer 40k?")
    assert hit is not None
    assert hit.franchise_id == "warhammer40k"
    assert hit.name == "Roboute Guilliman"


@pytest.mark.asyncio
async def test_turn_game_search_injects_warhammer_context(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    _ScriptedSession.responses = _catalog_responses()
    catalog = Warhammer40kCatalogClient(base_url="https://wahapedia.test/wh40k11ed")
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="game_search", query="Guilliman"),
        reply=FakeReply(ReplyDraft(text="Гілліман — примарх Ультрамаринів.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
    )
    with patch("yuko.integrations.warhammer40k.aiohttp.ClientSession", _ScriptedSession):
        result = await turns.handle(
            turn(chat_type="private", chat_id=7, text="Yuko who is Guilliman in Warhammer 40k?")
        )
    assert result.kind == "reply"
    assert "Roboute Guilliman" in reply.last_user_text
    assert "Warhammer 40,000" in reply.last_user_text
    assert "Space Marines" in reply.last_user_text
