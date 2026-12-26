from __future__ import annotations

import asyncio
from unittest.mock import patch

import aiohttp
import pytest

from tests.yuko.fakes import FakeAnime, FakeIntent, FakeReply, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.domain.turn import ReplyDraft
from yuko.integrations.catalog_names import default_starrail_name_resolver
from yuko.integrations.franchise import CatalogRegistry, extract_catalog_query
from yuko.integrations.starrail import (
    MATCH_KEYWORDS,
    StarRailCatalogClient,
    _best_index_match,
    clean_catalog_name,
    splash_url,
)
from yuko.repositories.users import PostgresUserRepository


class _SlowSession:
    def __init__(self, *args, **kwargs) -> None:
        self.timeout = kwargs.get("timeout") or aiohttp.ClientTimeout()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url, **_kwargs):
        return _SlowResponse(self.timeout)

    def head(self, url, allow_redirects=True, **_kwargs):
        return _SlowResponse(self.timeout)


class _SlowResponse:
    def __init__(self, timeout: aiohttp.ClientTimeout) -> None:
        self._timeout = timeout

    async def __aenter__(self):
        delay = float(self._timeout.total or 30)
        await asyncio.sleep(delay + 0.05)
        raise aiohttp.ServerTimeoutError("slow star rail")

    async def __aexit__(self, *args):
        return False


class _ScriptedSession:
    """Return canned JSON/HEAD by URL substring."""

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

    def _hit(self) -> tuple[int, object]:
        best: tuple[int, object] | None = None
        best_len = -1
        for key, payload in self._responses.items():
            if key in self._url and len(key) > best_len:
                best = payload
                best_len = len(key)
        return best if best is not None else (404, {"error": "not found"})

    @property
    def status(self) -> int:
        return self._hit()[0]

    async def json(self, content_type=None):
        return self._hit()[1]


class _ScriptedHead:
    def __init__(self, url: str, heads: dict[str, tuple[int, dict[str, str]]]) -> None:
        self._url = url
        self._heads = heads

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def _hit(self) -> tuple[int, dict[str, str]]:
        best: tuple[int, dict[str, str]] | None = None
        best_len = -1
        for key, payload in self._heads.items():
            if key in self._url and len(key) > best_len:
                best = payload
                best_len = len(key)
        if best is not None:
            return best
        if self._url.endswith(".png"):
            return (200, {"Content-Type": "image/png", "Content-Length": "1200"})
        return (404, {})

    @property
    def status(self) -> int:
        return self._hit()[0]

    @property
    def headers(self) -> dict[str, str]:
        return self._hit()[1]


def _avatar_index(*rows: dict) -> dict:
    items = {str(row["id"]): row for row in rows}
    return {"response": 200, "data": {"items": items}}


def _detail(payload: dict) -> dict:
    return {"response": 200, "data": payload}


_KAFKA_ROW = {
    "id": 1005,
    "name": "Kafka",
    "rank": 5,
    "types": {"pathType": "Warlock", "combatType": "Thunder"},
    "icon": "1005",
    "route": "Kafka",
}
_FIREFLY_ROW = {
    "id": 1310,
    "name": "Firefly",
    "rank": 5,
    "types": {"pathType": "Warrior", "combatType": "Fire"},
    "icon": "1310",
    "route": "Firefly",
}
_CASTORICE_ROW = {
    "id": 1407,
    "name": "Castorice",
    "rank": 5,
    "types": {"pathType": "Memory", "combatType": "Quantum"},
    "icon": "1407",
    "route": "Castorice",
}
_HERTA_ROW = {
    "id": 1013,
    "name": "Herta",
    "rank": 4,
    "types": {"pathType": "Mage", "combatType": "Ice"},
    "icon": "1013",
    "route": "Herta",
}
_THE_HERTA_ROW = {
    "id": 1401,
    "name": "The Herta",
    "rank": 5,
    "types": {"pathType": "Mage", "combatType": "Ice"},
    "icon": "1401",
    "route": "The Herta",
}
_MARCH_ROW = {
    "id": 1001,
    "name": "March 7th",
    "rank": 4,
    "types": {"pathType": "Knight", "combatType": "Ice"},
    "icon": "1001",
    "route": "March 7th",
}
_MARCH_HUNT_ROW = {
    "id": 1224,
    "name": "March 7th",
    "rank": 4,
    "types": {"pathType": "Rogue", "combatType": "Imaginary"},
    "icon": "1224",
    "route": "March 7th",
}
_SILVER_WOLF_999_ROW = {
    "id": 1506,
    "name": "Silver Wolf LV.<unbreak>999</unbreak>",
    "rank": 5,
    "types": {"pathType": "Elation", "combatType": "Imaginary"},
    "icon": "1506",
    "route": "Silver Wolf LV.<unbreak>999</unbreak>",
}
_SILVER_WOLF_ROW = {
    "id": 1006,
    "name": "Silver Wolf",
    "rank": 5,
    "types": {"pathType": "Warlock", "combatType": "Quantum"},
    "icon": "1006",
    "route": "Silver Wolf",
}
_YUKONG_ROW = {
    "id": 1207,
    "name": "Yukong",
    "rank": 4,
    "types": {"pathType": "Harmony", "combatType": "Imaginary"},
    "icon": "1207",
    "route": "Yukong",
}


def _kafka_detail() -> dict:
    return {
        **_KAFKA_ROW,
        "types": {
            "pathType": {"id": "Warlock", "name": "Nihility"},
            "combatType": {"id": "Thunder", "name": "Lightning"},
        },
        "fetter": {
            "faction": "Stellaron Hunters",
            "description": "A member of the Stellaron Hunters. Used Spirit Whisper to set up {NICKNAME}.",
        },
    }


def _firefly_detail() -> dict:
    return {
        **_FIREFLY_ROW,
        "types": {
            "pathType": {"id": "Warrior", "name": "Destruction"},
            "combatType": {"id": "Fire", "name": "Fire"},
        },
        "fetter": {
            "faction": "Stellaron Hunters",
            "description": "A member of the Stellaron Hunters, clad in mechanized armor known as SAM.",
        },
    }


def _yukong_detail() -> dict:
    return {
        **_YUKONG_ROW,
        "types": {
            "pathType": {"id": "Harmony", "name": "Harmony"},
            "combatType": {"id": "Imaginary", "name": "Imaginary"},
        },
        "fetter": {
            "faction": "Xianzhou Luofu",
            "description": "Head of the Sky-Faring Commission.",
        },
    }


def _base_responses(*rows: dict) -> dict[str, tuple[int, object]]:
    payload: dict[str, tuple[int, object]] = {"/avatar": (200, _avatar_index(*rows))}
    return payload


def test_clean_name_and_query_extract() -> None:
    assert clean_catalog_name("Silver Wolf LV.<unbreak>999</unbreak>") == "Silver Wolf LV.999"
    assert (
        extract_catalog_query(
            "Yuko who is Kafka in Star Rail?",
            franchise_keywords=MATCH_KEYWORDS,
        )
        == "kafka"
    )
    assert extract_catalog_query("Yuko?", franchise_keywords=MATCH_KEYWORDS) is None
    assert splash_url("1310", asset_base="https://cdn.test/UI") == (
        "https://cdn.test/UI/avatar/large/1310.png"
    )


def test_starrail_matches_franchise_keywords() -> None:
    client = StarRailCatalogClient()
    assert client.matches("любиш star rail?")
    assert client.matches("стар рейл скрін")
    assert client.matches("хто така Кафка у hsr?")
    assert not client.matches("просто матча в кафе")
    assert not client.matches("любиш genshin?")


def test_starrail_index_does_not_treat_yuko_as_yukong() -> None:
    index = [_YUKONG_ROW, _KAFKA_ROW]
    for query in ("юко", "Юко", "Yuko", "yuko", "Аналіз юко", "Аналіз Юко"):
        assert _best_index_match(query, index) is None
        for candidate in default_starrail_name_resolver().candidates(query):
            assert _best_index_match(candidate, index) is None
    yukong = _best_index_match("Yukong", index)
    assert yukong is not None
    assert yukong["name"] == "Yukong"
    assert _best_index_match("Yukong's", index)["name"] == "Yukong"
    assert _best_index_match("Yukong's photo", index)["name"] == "Yukong"
    assert _best_index_match("please Yukong's now", index)["name"] == "Yukong"
    assert _best_index_match("Kafka", index)["name"] == "Kafka"
    assert _best_index_match("Kafka's splash", index)["name"] == "Kafka"
    assert _best_index_match("Yuko's", index) is None
    assert _best_index_match("Yuko's photo", index) is None


def test_ua_starrail_aliases_and_genitive() -> None:
    resolver = default_starrail_name_resolver()
    assert resolver.alias("Кафка") == "Kafka"
    assert resolver.alias("Кафки") == "Kafka"
    assert resolver.alias("Світлячок") == "Firefly"
    assert resolver.alias("Світлячка") == "Firefly"
    assert resolver.alias("Світлячку") == "Firefly"
    assert resolver.alias("Ахерон") == "Acheron"
    assert resolver.alias("Ахерона") == "Acheron"
    assert resolver.alias("Герта") == "Herta"
    assert resolver.alias("Велика Герта") == "The Herta"
    assert resolver.alias("Фаенон") == "Phainon"
    assert resolver.alias("Касторія") == "Castorice"
    assert resolver.alias("Кірена") == "Cyrene"
    assert resolver.alias("Март 7") == "March 7th"
    assert resolver.latin_query("Кафки") == "Kafka"
    assert resolver.candidates("Кафки")[0] == "Kafka"


@pytest.mark.asyncio
async def test_starrail_fail_fast_does_not_block_for_minutes() -> None:
    client = StarRailCatalogClient(
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _SlowSession):
        result = await client.search("Kafka")
    elapsed = asyncio.get_running_loop().time() - started
    assert result is None
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_starrail_search_kafka_and_firefly_with_media() -> None:
    _ScriptedSession.responses = {
        "/avatar/1005": (200, _detail(_kafka_detail())),
        "/avatar/1310": (200, _detail(_firefly_detail())),
        **_base_responses(_KAFKA_ROW, _FIREFLY_ROW, _HERTA_ROW),
    }
    _ScriptedSession.heads = {}
    client = StarRailCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/hsr/assets/UI",
    )
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        kafka = await client.search("Kafka")
        firefly = await client.search("Firefly")
    assert kafka is not None
    assert kafka.name == "Kafka"
    assert kafka.entity_id == "1005"
    assert kafka.attribute("Path") == "Nihility"
    assert kafka.attribute("Element") == "Lightning"
    assert kafka.attribute("Faction") == "Stellaron Hunters"
    assert kafka.image_url == "https://yatta.test/hsr/assets/UI/avatar/large/1005.png"
    assert "Trailblazer" in kafka.summary
    assert firefly is not None
    assert firefly.name == "Firefly"
    assert firefly.attribute("Path") == "Destruction"
    assert firefly.image_url == "https://yatta.test/hsr/assets/UI/avatar/large/1310.png"
    assert "Stellaron Hunters" in client.format_context(kafka)


@pytest.mark.asyncio
async def test_starrail_cyrillic_and_genitive_hit() -> None:
    _ScriptedSession.responses = {
        "/avatar/1005": (200, _detail(_kafka_detail())),
        "/avatar/1310": (200, _detail(_firefly_detail())),
        **_base_responses(_KAFKA_ROW, _FIREFLY_ROW),
    }
    _ScriptedSession.heads = {}
    client = StarRailCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/hsr/assets/UI",
    )
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        nominative = await client.search("Кафка")
        genitive = await client.search("Кафки")
        firefly = await client.search("Світлячок")
    assert nominative is not None
    assert nominative.name == "Kafka"
    assert genitive is not None
    assert genitive.name == "Kafka"
    assert firefly is not None
    assert firefly.name == "Firefly"


@pytest.mark.asyncio
async def test_starrail_honest_miss_does_not_invent_hit() -> None:
    _ScriptedSession.responses = {
        "/avatar/1013": (
            200,
            _detail(
                {
                    **_HERTA_ROW,
                    "types": {
                        "pathType": {"id": "Mage", "name": "Erudition"},
                        "combatType": {"id": "Ice", "name": "Ice"},
                    },
                    "fetter": {"description": "Herta's puppet and genius society member."},
                }
            ),
        ),
        "/avatar/1401": (
            200,
            _detail(
                {
                    **_THE_HERTA_ROW,
                    "types": {
                        "pathType": {"id": "Mage", "name": "Erudition"},
                        "combatType": {"id": "Ice", "name": "Ice"},
                    },
                    "fetter": {"description": "The real Herta."},
                }
            ),
        ),
        **_base_responses(_HERTA_ROW, _THE_HERTA_ROW),
    }
    client = StarRailCatalogClient(base_url="https://yatta.test/api/v2/en")
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        assert await client.search("NobodyMcGuffin999") is None
        herta = await client.search("Herta")
        great = await client.search("The Herta")
    assert herta is not None
    assert herta.entity_id == "1013"
    assert great is not None
    assert great.entity_id == "1401"


@pytest.mark.asyncio
async def test_starrail_falls_back_to_icon_when_splash_too_large() -> None:
    _ScriptedSession.responses = {
        "/avatar/1407": (
            200,
            _detail(
                {
                    **_CASTORICE_ROW,
                    "types": {
                        "pathType": {"id": "Memory", "name": "Remembrance"},
                        "combatType": {"id": "Quantum", "name": "Quantum"},
                    },
                    "fetter": {"faction": "Amphoreus", "description": "Maiden of War."},
                }
            ),
        ),
        **_base_responses(_CASTORICE_ROW),
    }
    _ScriptedSession.heads = {
        "avatar/large/1407.png": (
            200,
            {"Content-Type": "image/png", "Content-Length": str(5 * 1024 * 1024 + 10)},
        ),
        "avatar/medium/1407.png": (200, {"Content-Type": "image/png", "Content-Length": "80000"}),
    }
    client = StarRailCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/hsr/assets/UI",
    )
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        entry = await client.search("Castorice")
    assert entry is not None
    assert entry.image_url == "https://yatta.test/hsr/assets/UI/avatar/medium/1407.png"


@pytest.mark.asyncio
async def test_starrail_strips_markup_and_prefers_original_march() -> None:
    _ScriptedSession.responses = {
        "/avatar/1506": (
            200,
            _detail(
                {
                    **_SILVER_WOLF_999_ROW,
                    "types": {
                        "pathType": {"id": "Elation", "name": "Elation"},
                        "combatType": {"id": "Imaginary", "name": "Imaginary"},
                    },
                    "fetter": {"description": "Silver Wolf at level 999."},
                }
            ),
        ),
        "/avatar/1006": (
            200,
            _detail(
                {
                    **_SILVER_WOLF_ROW,
                    "types": {
                        "pathType": {"id": "Warlock", "name": "Nihility"},
                        "combatType": {"id": "Quantum", "name": "Quantum"},
                    },
                    "fetter": {"faction": "Stellaron Hunters", "description": "Hacker."},
                }
            ),
        ),
        "/avatar/1001": (
            200,
            _detail(
                {
                    **_MARCH_ROW,
                    "types": {
                        "pathType": {"id": "Knight", "name": "Preservation"},
                        "combatType": {"id": "Ice", "name": "Ice"},
                    },
                    "fetter": {"faction": "Astral Express", "description": "Girl of ice."},
                }
            ),
        ),
        "/avatar/1224": (
            200,
            _detail(
                {
                    **_MARCH_HUNT_ROW,
                    "types": {
                        "pathType": {"id": "Rogue", "name": "The Hunt"},
                        "combatType": {"id": "Imaginary", "name": "Imaginary"},
                    },
                    "fetter": {"description": "March 7th on The Hunt."},
                }
            ),
        ),
        **_base_responses(
            _SILVER_WOLF_ROW,
            _SILVER_WOLF_999_ROW,
            _MARCH_HUNT_ROW,
            _MARCH_ROW,
        ),
    }
    _ScriptedSession.heads = {}
    client = StarRailCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/hsr/assets/UI",
    )
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        wolf = await client.search("Silver Wolf")
        wolf999 = await client.search("Silver Wolf LV.999")
        march = await client.search("March 7th")
    assert wolf is not None
    assert wolf.entity_id == "1006"
    assert wolf999 is not None
    assert wolf999.name == "Silver Wolf LV.999"
    assert wolf999.entity_id == "1506"
    assert march is not None
    assert march.entity_id == "1001"
    assert march.attribute("Path") == "Preservation"


@pytest.mark.asyncio
async def test_starrail_search_character_and_light_cone() -> None:
    cone = {
        "id": 23001,
        "name": "In the Night",
        "rank": 5,
        "types": {"pathType": "Rogue"},
        "icon": "23001",
        "route": "In the Night",
    }
    _ScriptedSession.responses = {
        "/equipment/23001": (
            200,
            _detail(
                {
                    **cone,
                    "types": {"pathType": {"id": "Rogue", "name": "The Hunt"}},
                    "description": "A light cone of the Hunt.",
                }
            ),
        ),
        "/avatar/1005": (200, _detail(_kafka_detail())),
        "/equipment": (200, {"response": 200, "data": {"items": {"23001": cone}}}),
        **_base_responses(_KAFKA_ROW),
    }
    _ScriptedSession.heads = {}
    client = StarRailCatalogClient(
        base_url="https://yatta.test/api/v2/en",
        asset_base="https://yatta.test/hsr/assets/UI",
    )
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        character = await client.search("Kafka")
        weapon = await client.search("In the Night", kinds=("light_cones",))
    assert character is not None
    assert character.name == "Kafka"
    assert weapon is not None
    assert weapon.name == "In the Night"
    assert weapon.kind == "light_cone"
    assert weapon.attribute("Path") == "The Hunt"
    assert weapon.image_url.endswith("/equipment/medium/23001.png")


@pytest.mark.asyncio
async def test_starrail_entry_cache_avoids_second_network_call() -> None:
    calls: list[str] = []

    class _CountingSession(_ScriptedSession):
        def get(self, url: str, **_kwargs):
            calls.append(url)
            return _ScriptedResponse(url, self.responses)

        def head(self, url: str, allow_redirects: bool = True, **_kwargs):
            calls.append(f"HEAD:{url}")
            return _ScriptedHead(url, self.heads)

    _CountingSession.responses = {
        "/avatar/1005": (200, _detail(_kafka_detail())),
    }
    _CountingSession.heads = {}
    client = StarRailCatalogClient(base_url="https://yatta.test/api/v2/en")
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _CountingSession):
        first = await client.get("characters", "1005")
        second = await client.get("characters", "1005")
    assert first is not None and second is not None
    assert first.name == second.name == "Kafka"
    assert sum(1 for url in calls if url.endswith("/avatar/1005")) == 1


@pytest.mark.asyncio
async def test_catalog_registry_prefers_starrail_when_text_matches() -> None:
    _ScriptedSession.responses = {
        "/avatar/1005": (200, _detail(_kafka_detail())),
        **_base_responses(_KAFKA_ROW),
    }
    _ScriptedSession.heads = {}
    starrail = StarRailCatalogClient(base_url="https://yatta.test/api/v2/en")
    registry = CatalogRegistry((starrail,))
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        hit = await registry.search("Kafka", text_hint="хто така Кафка у star rail?")
    assert hit is not None
    assert hit.franchise_id == "starrail"
    assert hit.name == "Kafka"


@pytest.mark.asyncio
async def test_turn_game_search_injects_starrail_context(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    _ScriptedSession.responses = {
        "/avatar/1005": (200, _detail(_kafka_detail())),
        **_base_responses(_KAFKA_ROW),
    }
    _ScriptedSession.heads = {}
    catalog = StarRailCatalogClient(base_url="https://yatta.test/api/v2/en")
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="game_search", query="Kafka"),
        reply=FakeReply(ReplyDraft(text="Кафка — мисливиця за Стеларронами.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
    )
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        result = await turns.handle(
            turn(chat_type="private", chat_id=7, text="Yuko who is Kafka in Star Rail?")
        )
    assert result.kind == "reply"
    assert "Kafka" in reply.last_user_text
    assert "Honkai: Star Rail" in reply.last_user_text
    assert "Nihility" in reply.last_user_text


@pytest.mark.asyncio
async def test_starrail_search_yuko_is_not_yukong() -> None:
    _ScriptedSession.responses = {
        "/avatar/1207": (200, _detail(_yukong_detail())),
        "/avatar/1005": (200, _detail(_kafka_detail())),
        **_base_responses(_YUKONG_ROW, _KAFKA_ROW),
    }
    _ScriptedSession.heads = {}
    client = StarRailCatalogClient(base_url="https://yatta.test/api/v2/en")
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        for query in ("юко", "Юко", "Yuko", "Аналіз юко", "Аналіз Юко"):
            assert await client.search(query) is None
        yukong = await client.search("Yukong")
        possessive = await client.search("Yukong's")
        ua = await client.search("юйкун")
        ua_comma = await client.search("Юйкун,")
        short = await client.search("юкун")
        kafka = await client.search("Kafka")
        kafka_possessive = await client.search("Kafka's")
    assert yukong is not None and yukong.name == "Yukong"
    assert possessive is not None and possessive.name == "Yukong"
    assert ua is not None and ua.name == "Yukong"
    assert ua_comma is not None and ua_comma.name == "Yukong"
    assert short is not None and short.name == "Yukong"
    assert kafka is not None and kafka.name == "Kafka"
    assert kafka_possessive is not None and kafka_possessive.name == "Kafka"


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", ["entity_lookup", "game_search"])
@pytest.mark.parametrize("query", ["юко", "Yuko"])
async def test_turn_analiz_yuko_does_not_prefetch_yukong(sessions, intent: str, query: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    _ScriptedSession.responses = {
        "/avatar/1207": (200, _detail(_yukong_detail())),
        **_base_responses(_YUKONG_ROW, _KAFKA_ROW),
    }
    _ScriptedSession.heads = {}
    catalog = StarRailCatalogClient(base_url="https://yatta.test/api/v2/en")
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent=intent, query=query),
        reply=FakeReply(ReplyDraft(text="Можу розібрати, що ти маєш на увазі.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=FakeAnime(miss=True),
        web=FakeWeb(miss=True),
    )
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        result = await turns.handle(
            turn(chat_type="private", chat_id=7, text="Аналіз юко")
        )
    assert result.kind == "reply"
    assert "Yukong" not in reply.last_user_text
    assert "Юйкун" not in reply.last_user_text
    assert "Honkai: Star Rail" not in reply.last_user_text


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", ["entity_lookup", "game_search", "none"])
async def test_turn_who_is_yukong_still_looks_up_yukong(sessions, intent: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    _ScriptedSession.responses = {
        "/avatar/1207": (200, _detail(_yukong_detail())),
        **_base_responses(_YUKONG_ROW, _KAFKA_ROW),
    }
    _ScriptedSession.heads = {}
    catalog = StarRailCatalogClient(base_url="https://yatta.test/api/v2/en")
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent=intent, query="Yukong" if intent != "none" else None),
        reply=FakeReply(ReplyDraft(text="Юйкун — героїня Гармонії.", language="uk")),
        catalogs=CatalogRegistry((catalog,)),
        anime=FakeAnime(miss=True),
        web=FakeWeb(miss=True),
    )
    with patch("yuko.integrations.starrail.aiohttp.ClientSession", _ScriptedSession):
        result = await turns.handle(
            turn(chat_type="private", chat_id=7, text="Юко, хто така Юйкун")
        )
    assert result.kind == "reply"
    assert "Yukong" in reply.last_user_text
    assert "Honkai: Star Rail" in reply.last_user_text
    assert "Harmony" in reply.last_user_text
