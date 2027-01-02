from __future__ import annotations

from typing import Any

import pytest

from yuko.integrations.anime import FallbackAnimeLookup
from yuko.integrations.mikai import (
    MikaiClient,
    format_added_date,
    format_anime_evidence,
    format_latest_releases_reply,
    format_team_works_reply,
    localize_release_progress,
    release_line,
    uk_plural,
    looks_like_latest_releases_ask,
    looks_like_anime_whats_new_ask,
    looks_like_link_ask,
    looks_like_ukrainian_dub_ask,
    ordered_releases,
    show_from_mikai,
    title_page_url,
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
        "ids": {"mikai": 11, "slug": "test-title", "mal": 21, "al": 22},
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
        "slug": "melvoice",
        "name": "Melvoice",
        "hasVoice": True,
        "hasSubs": True,
        "animeCount": 2,
        "links": {"youtube": "https://www.youtube.com/@ExampleStudio"},
    },
}

_TEAM_ANIME = {
    "ok": True,
    "pages": 1,
    "result": [
        {
            "ids": {"mikai": 21, "slug": "old-title"},
            "titles": {"ua": "Старий тайтл", "english": "Old Title"},
            "status": "finished",
            "episodes": 12,
        },
        {
            "ids": {"mikai": 11, "slug": "test-title"},
            "titles": {"ua": "Тестовий тайтл", "english": "Test Title"},
            "status": "ongoing",
            "episodes": 12,
        },
    ],
}

_PLAYER_OLD = {
    "ok": True,
    "result": {
        "anime": {
            "ids": {"mikai": 21, "slug": "old-title"},
            "titles": {"ua": "Старий тайтл", "english": "Old Title"},
        },
        "releases": [
            {
                "kind": "voice",
                "teams": [{"id": 30, "name": "Melvoice"}],
                "episodesCount": 12,
                "lastEpisode": 12,
                "updatedAt": "2026-12-31T09:55:17Z",
                "episodes": [
                    {
                        "number": 1,
                        "label": "1",
                        "addedAt": "2025-09-01T23:59:29Z",
                    }
                ],
            }
        ],
    },
}

_PLAYER_NEW = {
    "ok": True,
    "result": {
        "anime": {
            "ids": {"mikai": 11, "slug": "test-title"},
            "titles": {"ua": "Тестовий тайтл", "english": "Test Title"},
        },
        "releases": [
            {
                "kind": "voice",
                "teams": [{"id": 30, "name": "Melvoice"}],
                "episodesCount": 4,
                "lastEpisode": 4,
                "updatedAt": "2026-12-14T22:46:30Z",
                "episodes": [
                    {
                        "number": 4,
                        "label": "4",
                        "addedAt": "2026-12-14T22:46:30Z",
                    }
                ],
            },
            {
                "kind": "sub",
                "teams": [{"id": 30, "name": "Melvoice"}],
                "episodesCount": 6,
                "lastEpisode": 6,
                "episodes": [
                    {
                        "number": 6,
                        "label": "6",
                        "addedAt": "2026-11-10T23:08:16Z",
                    }
                ],
            },
        ],
    },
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
        if "/updates" in url:
            return _Response(
                {
                    "ok": True,
                    "result": [
                        {
                            "anime": {
                                "ids": {"mikai": 11, "slug": "test-title"},
                                "titles": {"ua": "Тестовий тайтл", "english": "Test Title"},
                            },
                            "teams": [{"id": 30, "name": "Melvoice"}],
                            "kind": "voice",
                            "episode": 4,
                            "publishedAt": "2026-12-31T09:55:17Z",
                        },
                        {
                            "anime": {
                                "ids": {"mikai": 12, "slug": "older-title"},
                                "titles": {"ua": "Старіший тайтл"},
                            },
                            "teams": [{"id": 2, "name": "Other Team"}],
                            "kind": "voice",
                            "episode": 1,
                        },
                    ],
                }
            )
        if url.rstrip("/").endswith("/teams/30"):
            return _Response(_TEAM)
        if "/anime/21/player" in url:
            return _Response(_PLAYER_OLD)
        if "/anime/11/player" in url:
            return _Response(_PLAYER_NEW)
        if "/anime/11" in url:
            return _Response(_DETAIL)
        if "/anime?" in url or url.endswith("/anime"):
            if "teams=30" in url:
                return _Response(_TEAM_ANIME)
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
    assert show["url"] == "https://mikai.me/anime/11-test-title"
    assert show["title_ukrainian"] == "Тестовий тайтл"
    evidence = format_anime_evidence(show)
    assert evidence.index("Melvoice") < evidence.index("Other Team")
    assert "Poster Author" in evidence
    assert "https://mikai.me/anime/11-test-title" in evidence
    assert "lead with this Ukrainian title" in evidence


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
    assert "https://mikai.me/anime/11-test-title" in block
    assert "Newest by first-added episode:" in block
    assert "14.12.2026" in block
    assert "/teams/30/anime" not in " ".join(url for _method, url, _headers in session.calls)


@pytest.mark.asyncio
async def test_latest_releases_keep_newest_melvoice_episodes_first() -> None:
    session = _Session()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    rows = await client.latest_team_releases(limit=8)
    assert [row["title"] for row in rows] == ["Тестовий тайтл", "Старий тайтл"]
    assert rows[0]["episode"] == 4
    assert rows[0]["added_at"] == "2026-12-14T22:46:30Z"
    assert rows[0]["url"] == "https://mikai.me/anime/11-test-title"
    assert rows[-1]["title"] == "Старий тайтл"
    reply = format_latest_releases_reply(rows, "uk")
    assert reply.startswith("<b>Останні релізи Melodic Voice</b>")
    assert "4 серії" in reply
    assert "14 грудня" in reply
    assert 'href="https://mikai.me/anime/11-test-title"' in reply
    assert "\nhttps://mikai.me/" not in reply
    assert reply.index("Тестовий тайтл") < reply.index("Старий тайтл")
    assert reply.count("Тестовий тайтл") == 1
    assert "/updates" not in " ".join(url for _method, url, _headers in session.calls)


@pytest.mark.asyncio
async def test_latest_releases_keep_one_newest_episode_per_title() -> None:
    class _ManyEpisodes(_Session):
        def get(self, url: str, **kwargs: Any) -> _Response:
            headers = dict(kwargs.get("headers") or {})
            self.calls.append(("GET", url, headers))
            if "/anime/11/player" in url:
                return _Response(
                    {
                        "ok": True,
                        "result": {
                            "releases": [
                                {
                                    "kind": "voice",
                                    "teams": [{"id": 30, "name": "Melvoice"}],
                                    "episodesCount": 8,
                                    "lastEpisode": 8,
                                    "episodes": [
                                        {
                                            "number": number,
                                            "addedAt": f"2026-12-{10 + number:02d}T12:00:00Z",
                                        }
                                        for number in range(2, 10)
                                    ],
                                }
                            ]
                        },
                    }
                )
            if "/anime/12/player" in url:
                return _Response(
                    {
                        "ok": True,
                        "result": {
                            "releases": [
                                {
                                    "kind": "voice",
                                    "teams": [{"id": 30, "name": "Melvoice"}],
                                    "episodesCount": 1,
                                    "lastEpisode": 1,
                                    "episodes": [
                                        {"number": 1, "addedAt": "2026-12-13T12:00:00Z"}
                                    ],
                                }
                            ]
                        },
                    }
                )
            if "/anime/13/player" in url:
                return _Response(
                    {
                        "ok": True,
                        "result": {
                            "releases": [
                                {
                                    "kind": "sub",
                                    "teams": [{"id": 30, "name": "Melvoice"}],
                                    "episodesCount": 3,
                                    "lastEpisode": 3,
                                    "episodes": [
                                        {"number": 3, "addedAt": "2026-12-11T12:00:00Z"}
                                    ],
                                }
                            ]
                        },
                    }
                )
            if "teams=30" in url:
                return _Response(
                    {
                        "ok": True,
                        "pages": 1,
                        "result": [
                            {
                                "ids": {"mikai": 11, "slug": "test-title"},
                                "titles": {"ua": "Тестовий тайтл"},
                            },
                            {
                                "ids": {"mikai": 12, "slug": "other-title"},
                                "titles": {"ua": "Інший тайтл"},
                            },
                            {
                                "ids": {"mikai": 13, "slug": "third-title"},
                                "titles": {"ua": "Третій тайтл"},
                            },
                        ],
                    }
                )
            return super().get(url, **kwargs)

    session = _ManyEpisodes()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    rows = await client.latest_team_releases(limit=8)
    assert [row["title"] for row in rows] == ["Тестовий тайтл", "Інший тайтл", "Третій тайтл"]
    assert rows[0]["episode"] == 9
    assert rows[0]["added_at"] == "2026-12-19T12:00:00Z"
    assert rows[1]["episode"] == 1
    first_calls = len(session.calls)
    again = await client.latest_team_releases(limit=2)
    assert [row["title"] for row in again] == ["Тестовий тайтл", "Інший тайтл"]
    assert len(session.calls) == first_calls
    assert looks_like_latest_releases_ask("Юко, останні релізи Melvoice")
    voice = await client.latest_ukrainian_releases(limit=8)
    assert [row["title"] for row in voice] == ["Тестовий тайтл", "Старіший тайтл"]
    assert voice[1]["team"] == "Other Team"
    assert looks_like_ukrainian_dub_ask("А в українській озвучці ?")
    assert looks_like_anime_whats_new_ask("Юко що там нового в аніме")
    assert looks_like_anime_whats_new_ask("новини аніме")
    assert client.is_primary_team_only("Melodic Voice")
    assert looks_like_link_ask("дай посилання")
    assert not looks_like_link_ask("Юко, що там по посиланню в новинах?")
    assert not looks_like_link_ask("blink the café lights")


@pytest.mark.asyncio
async def test_team_search_strips_the_primary_team_name() -> None:
    session = _Session()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    show = await client.search("Test Title Melodic Voice")
    assert show is not None
    search_urls = [url for method, url, _headers in session.calls if method == "GET" and "search=" in url]
    assert search_urls
    assert "Melodic" not in search_urls[0]
    assert "Test" in search_urls[0]


def test_team_reply_keeps_progress_and_full_links() -> None:
    reply = format_team_works_reply(
        {
            "name": "Melvoice",
            "anime_count": 2,
            "team_url": "https://mikai.me/team/melvoice",
            "recent": [
                {
                    "title": "Тестовий тайтл",
                    "title_ukrainian": "Тестовий тайтл",
                    "progress": "Melvoice (dub): 4 episodes, last episode 4 of 12",
                    "url": "https://mikai.me/anime/11-test-title",
                    "added_at": "2026-12-14T22:46:30Z",
                }
            ],
            "unfinished": [
                {
                    "title": "Тестовий тайтл",
                    "title_ukrainian": "Тестовий тайтл",
                    "progress": "Melvoice (dub): 4 episodes, last episode 4 of 12",
                    "url": "https://mikai.me/anime/11-test-title",
                    "added_at": "2026-12-14T22:46:30Z",
                }
            ],
        },
        "uk",
    )
    assert "Тестовий тайтл" in reply
    assert "4 серії" in reply
    assert "4 episodes" not in reply
    assert "2 тайтли" in reply
    assert "14.12.2026" in reply
    assert "https://mikai.me/anime/11-test-title" in reply
    assert "https://mikai." != reply[-14:]


def test_added_date_uses_oslo_calendar_day() -> None:
    assert format_added_date("2026-12-14T22:46:30Z", "uk") == "14.12.2026"
    assert format_added_date("2026-12-14T22:46:30Z", "en") == "14 Dec 2026"
    assert format_added_date("2025-09-01T23:59:29Z", "uk") == "02.09.2025"


@pytest.mark.asyncio
async def test_latest_releases_look_past_a_short_updated_page() -> None:
    class _WideCatalog(_Session):
        def get(self, url: str, **kwargs: Any) -> _Response:
            headers = dict(kwargs.get("headers") or {})
            self.calls.append(("GET", url, headers))
            if "/player" in url:
                mikai_id = url.rstrip("/").split("/")[-2]
                added = "2026-12-14T22:46:30Z" if mikai_id == "40" else "2025-01-01T00:00:00Z"
                title = "Новий тайтл" if mikai_id == "40" else f"Старий {mikai_id}"
                slug = "new-title" if mikai_id == "40" else f"old-{mikai_id}"
                return _Response(
                    {
                        "ok": True,
                        "result": {
                            "releases": [
                                {
                                    "kind": "voice",
                                    "teams": [{"id": 30, "name": "Melvoice"}],
                                    "episodesCount": 1,
                                    "lastEpisode": 1,
                                    "episodes": [
                                        {"number": 1, "addedAt": added},
                                    ],
                                }
                            ]
                        },
                    }
                )
            if "teams=30" in url:
                rows = []
                for index in range(20):
                    mikai_id = 21 + index
                    rows.append(
                        {
                            "ids": {
                                "mikai": mikai_id,
                                "slug": "new-title" if mikai_id == 40 else f"old-{mikai_id}",
                            },
                            "titles": {
                                "ua": "Новий тайтл" if mikai_id == 40 else f"Старий {mikai_id}"
                            },
                            "status": "finished",
                            "episodes": 1,
                        }
                    )
                return _Response({"ok": True, "pages": 1, "result": rows})
            return super().get(url, **kwargs)

    session = _WideCatalog()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    rows = await client.latest_team_releases(limit=8)
    assert rows[0]["title"] == "Новий тайтл"
    assert rows[0]["url"] == "https://mikai.me/anime/40-new-title"
    first_calls = len(session.calls)
    again = await client.latest_team_releases(limit=8)
    assert again[0]["title"] == "Новий тайтл"
    assert len(session.calls) == first_calls
    works = await client.team_works_snapshot()
    assert works is not None
    assert works["recent"][0]["title"] == "Новий тайтл"
    assert works["recent"][0]["added_at"] == "2026-12-14T22:46:30Z"


@pytest.mark.asyncio
async def test_partial_player_failure_is_not_cached() -> None:
    class _FlakyPlayer(_Session):
        def __init__(self) -> None:
            super().__init__()
            self.fail_old = True

        def get(self, url: str, **kwargs: Any) -> _Response:
            if self.fail_old and "/anime/21/player" in url:
                headers = dict(kwargs.get("headers") or {})
                self.calls.append(("GET", url, headers))
                return _Response({"ok": False}, status=503)
            return super().get(url, **kwargs)

    session = _FlakyPlayer()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    first = await client.latest_team_releases(limit=8)
    assert [row["title"] for row in first] == ["Тестовий тайтл"]
    session.fail_old = False
    failed_calls = len([url for _method, url, _headers in session.calls if "/anime/21/player" in url])
    second = await client.latest_team_releases(limit=8)
    assert second[-1]["title"] == "Старий тайтл"
    player_calls = [url for _method, url, _headers in session.calls if "/anime/21/player" in url]
    assert len(player_calls) > failed_calls


def test_title_page_url_needs_the_slug() -> None:
    assert title_page_url({"mikai": 11, "slug": "test-title"}) == "https://mikai.me/anime/11-test-title"
    assert title_page_url({"mikai": 11}) == ""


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


def test_ukrainian_progress_and_title_counts_use_plural_forms() -> None:
    release = {
        "kind": "voice",
        "teams": [{"id": 30, "name": "Melvoice"}],
        "episodesCount": 1,
        "lastEpisode": 1,
    }
    assert release_line(release, total=12, language="uk") == (
        "Melvoice (озвучення): 1 серія, остання серія 1 з 12"
    )
    release["episodesCount"] = 4
    release["lastEpisode"] = 4
    assert "4 серії" in release_line(release, total=12, language="uk")
    release["episodesCount"] = 9
    release["lastEpisode"] = 9
    assert "9 серій" in release_line(release, total=12, language="uk")
    release["episodesCount"] = 21
    assert "21 серія" in release_line(release, language="uk")
    release["episodesCount"] = 22
    assert "22 серії" in release_line(release, language="uk")
    release["episodesCount"] = 11
    assert "11 серій" in release_line(release, language="uk")
    assert uk_plural(1, "тайтл", "тайтли", "тайтлів") == "тайтл"
    assert uk_plural(2, "тайтл", "тайтли", "тайтлів") == "тайтли"
    assert uk_plural(5, "тайтл", "тайтли", "тайтлів") == "тайтлів"
    assert uk_plural(11, "тайтл", "тайтли", "тайтлів") == "тайтлів"
    assert uk_plural(21, "тайтл", "тайтли", "тайтлів") == "тайтл"
    assert uk_plural(71, "тайтл", "тайтли", "тайтлів") == "тайтл"
    english = format_team_works_reply(
        {
            "name": "Melvoice",
            "anime_count": 71,
            "recent": [
                {
                    "title": "Test Title",
                    "title_english": "Test Title",
                    "progress": "Melvoice (dub): 9 episodes, last episode 9 of 12",
                    "url": "https://mikai.me/anime/11-test-title",
                }
            ],
        },
        "en",
    )
    assert "71 titles on Mikai" in english
    assert "9 episodes, last episode 9 of 12" in english
    ukrainian = format_team_works_reply(
        {
            "name": "Melvoice",
            "anime_count": 71,
            "recent": [
                {
                    "title": "Тестовий тайтл",
                    "title_ukrainian": "Тестовий тайтл",
                    "progress": "Melvoice (dub): 9 episodes, last episode 9 of 12",
                    "url": "https://mikai.me/anime/11-test-title",
                }
            ],
        },
        "uk",
    )
    assert "71 тайтл" in ukrainian
    assert "71 тайтлів" not in ukrainian
    assert "Melvoice (озвучення): 9 серій, остання серія 9 з 12" in ukrainian
    assert localize_release_progress(
        "Melvoice (subtitles): 1 episode, last episode 1 of 12", "uk"
    ) == "Melvoice (субтитри): 1 серія, остання серія 1 з 12"
    show = show_from_mikai(
        _DETAIL["result"],
        synopsis_limit=200,
        primary_team_id=30,
        primary_team_name="Melvoice",
    )
    evidence = format_anime_evidence(show, language="uk")
    assert "4 серії" in evidence
    assert "Постер: Poster Author, Melvoice" in evidence
    assert "4 episodes" not in evidence


def test_unfinished_dubs_use_stored_episode_counts() -> None:
    client = MikaiClient(session=_Session())  # type: ignore[arg-type]
    item = client._team_work_item(
        {
            "title": "Тестовий тайтл",
            "primary_team_progress": "Melvoice (озвучення): 4 серії, остання серія 4 з 12",
            "primary_episode_counts": [4, 6],
            "episodes_total": 12,
        }
    )
    assert item["unfinished"] is True
    finished = client._team_work_item(
        {
            "title": "Тестовий тайтл",
            "primary_team_progress": "Melvoice (dub): 12 episodes, last episode 12 of 12",
            "primary_episode_counts": [12],
            "episodes_total": 12,
        }
    )
    assert finished["unfinished"] is False


@pytest.mark.asyncio
async def test_ukrainian_dub_list_keeps_one_newest_episode_per_title() -> None:
    class _FloodedUpdates(_Session):
        def get(self, url: str, **kwargs: Any) -> _Response:
            headers = dict(kwargs.get("headers") or {})
            self.calls.append(("GET", url, headers))
            if "/updates" not in url:
                return super().get(url, **kwargs)
            if "page=2" in url:
                rows = []
                for index, title in enumerate(
                    (
                        "Другий тайтл",
                        "Третій тайтл",
                        "Четвертий тайтл",
                        "П'ятий тайтл",
                        "Шостий тайтл",
                        "Сьомий тайтл",
                        "Восьмий тайтл",
                    ),
                    start=12,
                ):
                    rows.append(
                        {
                            "anime": {
                                "ids": {"mikai": index, "slug": f"title-{index}"},
                                "titles": {"ua": title},
                            },
                            "teams": [{"id": 2, "name": "Other Team"}],
                            "kind": "voice",
                            "episode": 1,
                            "publishedAt": f"2026-12-{index:02d}T09:00:00Z",
                        }
                    )
                return _Response({"ok": True, "result": rows})
            rows = [
                {
                    "anime": {
                        "ids": {"mikai": 11, "slug": "test-title"},
                        "titles": {"ua": "Тестовий тайтл", "english": "Test Title"},
                    },
                    "teams": [{"id": 30, "name": "Melvoice"}],
                    "kind": "voice",
                    "episode": episode,
                    "publishedAt": f"2026-12-31T09:{episode:02d}:00Z",
                }
                for episode in range(8, 0, -1)
            ]
            rows.extend({"kind": "sub"} for _ in range(92))
            return _Response({"ok": True, "result": rows})

    session = _FloodedUpdates()
    client = MikaiClient(endpoint="https://mikai.test/public/v1", session=session)  # type: ignore[arg-type]
    rows = await client.latest_ukrainian_releases(limit=8)
    assert [row["title"] for row in rows] == [
        "Тестовий тайтл",
        "Другий тайтл",
        "Третій тайтл",
        "Четвертий тайтл",
        "П'ятий тайтл",
        "Шостий тайтл",
        "Сьомий тайтл",
        "Восьмий тайтл",
    ]
    assert rows[0]["episode"] == 8
    assert sum(1 for row in rows if row["title"] == "Тестовий тайтл") == 1
    update_calls = [url for method, url, _headers in session.calls if method == "GET" and "/updates" in url]
    assert any("page=2" in url for url in update_calls)
    first_calls = len(session.calls)
    again = await client.latest_ukrainian_releases(limit=8)
    assert [row["title"] for row in again] == [row["title"] for row in rows]
    assert len(session.calls) == first_calls
