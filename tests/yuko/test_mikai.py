from __future__ import annotations

from typing import Any

import pytest

from yuko.integrations.anime import FallbackAnimeLookup
from yuko.integrations.mikai import (
    MikaiClient,
    format_anime_evidence,
    ordered_releases,
    show_from_mikai,
)


_SEARCH = {
    "ok": True,
    "result": [
        {
            "ids": {"mikai": 11, "mal": 21, "al": 22, "slug": "test-title"},
            "titles": {"ua": "Тестовий тайтл", "english": "Test Title", "original": "テスト"},
            "images": {"poster": {"big": {"jpg": "https://images.example/poster.jpg"}}},
            "status": "ongoing",
            "episodes": 12,
        }
    ],
}

_DETAIL = {
    "ok": True,
    "result": {
        "ids": {"mikai": 11, "mal": 21, "al": 22},
        "titles": {"ua": "Тестовий тайтл", "english": "Test Title"},
        "description": "Український опис тайтлу.",
        "status": "ongoing",
        "episodes": {"total": 12, "aired": 8, "localized": 4},
        "scores": {"mikai": 8.4, "mal": 8.1},
        "releases": [
            {
                "kind": "voice",
                "teams": [{"id": 2, "name": "Other Team"}],
                "episodesCount": 8,
                "lastEpisode": 8,
            },
            {
                "kind": "voice",
                "teams": [{"id": 30, "name": "Melvoice"}],
                "episodesCount": 4,
                "lastEpisode": 4,
            },
            {
                "kind": "sub",
                "teams": [{"id": 30, "name": "Melvoice"}],
                "episodesCount": 6,
                "lastEpisode": 6,
            },
        ],
        "uaPosters": [
            {
                "author": "Poster Author",
                "team": {"id": 30, "name": "Melvoice"},
                "images": {"poster": {"big": {"jpg": "https://images.example/ua.jpg"}}},
            }
        ],
    },
}

_TEAM = {
    "ok": True,
    "result": {
        "id": 30,
        "name": "Melvoice",
        "hasVoice": True,
        "hasSubs": True,
        "animeCount": 2,
        "links": {"youtube": "https://www.youtube.com/@ExampleStudio"},
    },
}

_TEAM_ANIME = {
    "ok": True,
    "result": [
        {
            "ids": {"mikai": 11},
            "titles": {"ua": "Тестовий тайтл", "english": "Test Title"},
            "status": "ongoing",
            "episodes": 12,
        }
    ],
}


class _Response:
    def __init__(self, payload: dict[str, Any], status: int = 200) -> None:
        self._payload = payload
        self.status = status
        self.headers = {"ETag": '"tag"'}

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def json(self, content_type: str | None = None) -> dict[str, Any]:
        return self._payload


class _Session:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str]]] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        headers = dict(kwargs.get("headers") or {})
        self.calls.append(("GET", url, headers))
        if "/teams/30/anime" in url:
            return _Response(_TEAM_ANIME)
        if url.rstrip("/").endswith("/teams/30"):
            return _Response(_TEAM)
        if "/anime/11" in url:
            return _Response(_DETAIL)
        if "/anime?" in url or url.endswith("/anime"):
            if "statuses=ongoing" in url:
                rows = []
                for index in range(8):
                    rows.append(
                        {
                            "ids": {"mikai": 100 + index, "mal": 200 + index},
                            "titles": {"ua": f"Тайтл {index}", "english": f"Title {index}"},
                            "status": "ongoing",
                        }
                    )
                return _Response({"ok": True, "result": rows})
            return _Response(_SEARCH)
        return _Response({"ok": False}, status=404)

    def post(self, url: str, **kwargs: Any) -> _Response:
        headers = dict(kwargs.get("headers") or {})
        self.calls.append(("POST", url, headers))
        return _Response({"ok": True, "result": {"userAgent": "Yuko/1.0"}}, status=201)


def test_primary_team_releases_come_first() -> None:
    rows = ordered_releases(_DETAIL["result"]["releases"], primary_team_id=30)
    assert [row["teams"][0]["name"] for row in rows[:2]] == ["Melvoice", "Melvoice"]
    show = show_from_mikai(
        _DETAIL["result"],
        synopsis_limit=200,
        primary_team_id=30,
        primary_team_name="Melvoice",
    )
    assert show["title"] == "Тестовий тайтл"
    assert show["synopsis"].startswith("Український опис")
    assert show["dubbing"][0].startswith("Melvoice")
    assert "4 episodes" in show["primary_team_progress"]
    assert "last episode 4" in show["primary_team_progress"]
    assert show["poster_credit"] == "Poster: Poster Author, Melvoice"
    evidence = format_anime_evidence(show)
    assert evidence.index("Melvoice") < evidence.index("Other Team")
    assert "Poster Author" in evidence


def test_client_recognizes_melodic_voice_aliases() -> None:
    client = MikaiClient(session=_Session())  # type: ignore[arg-type]
    assert client.mentions_primary_team("що озвучив Melodic Voice")
    assert client.mentions_primary_team("скільки серій Melvoice")
    assert not client.mentions_primary_team("розкажи про Фрірен")


@pytest.mark.asyncio
async def test_ukrainian_search_loads_detail_and_names_the_client() -> None:
    session = _Session()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    show = await client.search("Тестовий тайтл")
    assert show is not None
    assert show["title"] == "Тестовий тайтл"
    assert show["source"] == "mikai"
    assert show["dubbing"][0].startswith("Melvoice")
    assert session.calls[0][2]["User-Agent"].startswith("Yuko/")
    assert any("/anime/11" in url for _method, url, _headers in session.calls)
    assert all("Authorization" not in headers for _method, _url, headers in session.calls)


@pytest.mark.asyncio
async def test_team_context_reports_release_progress() -> None:
    session = _Session()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    block = await client.primary_team_context("Тестовий тайтл")
    assert block is not None
    assert "Melvoice" in block
    assert "Melodic Voice" in block
    assert "Тестовий тайтл" in block
    assert "last episode 4" in block


@pytest.mark.asyncio
async def test_fallback_uses_anilist_when_mikai_misses() -> None:
    class _Miss:
        async def search(self, query: str) -> None:
            return None

        async def currently_airing(self, limit: int = 8) -> list:
            return []

        async def search_many(self, query: str, limit: int = 5) -> list:
            return []

    class _Hit:
        async def search(self, query: str) -> dict[str, str]:
            return {"title": "Fallback", "source": "anilist"}

        async def currently_airing(self, limit: int = 8) -> list:
            return []

        async def search_many(self, query: str, limit: int = 5) -> list:
            return []

    lookup = FallbackAnimeLookup((_Miss(), _Hit()))
    hit = await lookup.search("missing")
    assert hit == {"title": "Fallback", "source": "anilist"}


@pytest.mark.asyncio
async def test_airing_cache_keeps_enough_titles_for_a_larger_limit() -> None:
    session = _Session()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    first = await client.currently_airing(limit=5)
    second = await client.currently_airing(limit=8)
    assert len(first) == 5
    assert len(second) == 8
    airing_calls = [url for method, url, _headers in session.calls if method == "GET" and "statuses=ongoing" in url]
    assert len(airing_calls) == 1
    assert "limit=20" in airing_calls[0]


def test_poster_credit_requires_the_ukrainian_poster_image() -> None:
    item = dict(_DETAIL["result"])
    item["uaPosters"] = [{"author": "Poster Author", "team": {"name": "Melvoice"}, "images": {}}]
    show = show_from_mikai(
        item,
        synopsis_limit=200,
        primary_team_id=30,
        primary_team_name="Melvoice",
    )
    assert show["poster_credit"] == ""
    assert show["image_url"] is None
