from __future__ import annotations

import json
from typing import Any

import pytest

from yuko.integrations.melvoice_channel import (
    MelvoiceChannelClient,
    confident_post_url,
    parse_release_post,
    parse_release_posts,
    pick_mikai_match,
    post_confirms_release,
    titles_close,
)
from yuko.integrations.mikai import format_airing_reply, looks_like_anime_whats_new_ask


_POST = (
    "🪖 Військова історія маленької дівчинки сезон 2 / Youjo Senki II (2026) 🎙 "
    "◀️ Серія 09 - Екскурсія "
    "Озвучення - https://t.me/melvoice/4193 "
    "Субтитри - https://t.me/melvoice/4194"
)


def test_anime_news_asks_include_short_news_wording() -> None:
    assert looks_like_anime_whats_new_ask("Юко що там нового в аніме")
    assert looks_like_anime_whats_new_ask("новини аніме")
    assert looks_like_anime_whats_new_ask("anime news")
    assert not looks_like_anime_whats_new_ask("новини Steam")


def test_parse_release_post_reads_title_episode_and_public_links() -> None:
    parsed = parse_release_post(_POST)
    assert parsed is not None
    assert parsed["episode"] == 9
    assert "маленької дівчинки" in parsed["title"]
    assert parsed["title_english"] == "Youjo Senki II"
    assert parsed["dub_url"] == "https://t.me/melvoice/4193"
    assert parsed["sub_url"] == "https://t.me/melvoice/4194"
    assert parse_release_post("Каталог оновлено https://t.me/melvoice/4191") is None
    mastodon = (
        "<p>🪖 Військова історія маленької дівчинки сезон 2 / Youjo Senki II (2026)<br>🎙</p>"
        "<p>◀️  Серія 09 - Екскурсія</p>"
        '<p>Озвучення - <a href="https://t.me/melvoice/4193">'
        '<span class="invisible">https://</span><span class="">t.me/melvoice/4193</span></a><br>'
        'Cубтитри - <a href="https://t.me/melvoice/4194">'
        '<span class="invisible">https://</span><span class="">t.me/melvoice/4194</span></a></p>'
    )
    parsed_html = parse_release_post(mastodon)
    assert parsed_html is not None
    assert parsed_html["dub_url"] == "https://t.me/melvoice/4193"
    assert parsed_html["sub_url"] == "https://t.me/melvoice/4194"
    pipe = parse_release_post(
        "Перекур за супермаркетом з тобою | Super no Ura de Yani Suu Futari (2026) "
        "Серія 09 Озвучення - https://t.me/melvoice/4165"
    )
    assert pipe is not None
    assert pipe["title_english"] == "Super no Ura de Yani Suu Futari"
    banner = parse_release_post(
        "‼️⏺ПРОЄКТ ЗАВЕРШЕНО⏺‼️🛒Перекур за супермаркетом з тобою | "
        "Super no Ura de Yani Suu Futari (2026) Серія 11 "
        "Озвучення - https://t.me/melvoice/4182"
    )
    assert banner is not None
    assert banner["title"] == "Перекур за супермаркетом з тобою"
    assert banner["episode"] == 11
    assert confident_post_url(
        {
            "title": "Перекур за супермаркетом з тобою",
            "title_ukrainian": "Перекур за супермаркетом з тобою",
            "episode": 11,
            "kind": "dub",
        },
        [banner],
    ) == "https://t.me/melvoice/4182"


def test_confident_match_requires_one_title_and_episode() -> None:
    posts = [parse_release_post(_POST)]
    row = {
        "title": "Військова історія маленької дівчинки сезон 2",
        "title_ukrainian": "Військова історія маленької дівчинки сезон 2",
        "title_english": "Youjo Senki II",
        "episode": 9,
        "kind": "dub",
    }
    assert confident_post_url(row, posts) == "https://t.me/melvoice/4193"
    row["kind"] = "subtitles"
    assert confident_post_url(row, posts) == "https://t.me/melvoice/4194"
    row["episode"] = 8
    assert confident_post_url(row, posts) == ""
    row["episode"] = 9
    row["title"] = "Інший тайтл"
    row["title_ukrainian"] = "Інший тайтл"
    row["title_english"] = "Other Title"
    assert confident_post_url(row, posts) == ""
    season_one = {
        "title": "Військова історія маленької дівчинки",
        "title_ukrainian": "Військова історія маленької дівчинки",
        "title_english": "Youjo Senki",
        "episode": 9,
        "kind": "dub",
    }
    assert confident_post_url(season_one, posts) == ""
    assert post_confirms_release(
        "Серія 09\nВійськова історія маленької дівчинки сезон 2 / Youjo Senki II (2026)",
        {
            "title": "Військова історія маленької дівчинки сезон 2",
            "title_ukrainian": "Військова історія маленької дівчинки сезон 2",
            "episode": 9,
        },
    )
    assert not post_confirms_release(
        "Серія 09\nВійськова історія маленької дівчинки сезон 2 / Youjo Senki II (2026)",
        season_one,
    )


def test_airing_reply_appends_melvoice_and_keeps_news_when_releases_are_missing() -> None:
    shows = [
        {
            "title": "Тестовий тайтл",
            "title_ukrainian": "Тестовий тайтл",
            "url": "https://mikai.me/anime/11-test-title",
        }
    ]
    releases = [
        {
            "title": "Військова історія маленької дівчинки сезон 2",
            "title_ukrainian": "Військова історія маленької дівчинки сезон 2",
            "kind": "dub",
            "episode": 9,
            "added_at": "2026-12-14T22:46:30Z",
            "url": "https://mikai.me/anime/11-test-title",
            "telegram_url": "https://t.me/melvoice/4193",
        }
    ]
    reply = format_airing_reply(shows, "uk", releases=releases)
    assert "Що зараз нового в аніме" in reply
    assert "Останні релізи Melodic Voice" in reply
    assert "9 серій" in reply
    assert 'href="https://t.me/melvoice/4193"' in reply
    assert "Дивитися в Telegram" in reply
    plain = format_airing_reply(shows, "uk", releases=[])
    assert "Тестовий тайтл" in plain
    assert "Останні релізи Melodic Voice" not in plain
    unmatched = format_airing_reply(
        shows,
        "uk",
        releases=[{**releases[0], "telegram_url": ""}],
    )
    assert 'href="https://mikai.me/anime/11-test-title"' in unmatched
    assert "t.me/melvoice" not in unmatched
    assert "\nhttps://" not in unmatched


class _Response:
    def __init__(self, payload: Any, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def text(self) -> str:
        return self._payload if isinstance(self._payload, str) else ""

    async def json(self, content_type: str | None = None) -> Any:
        return self._payload


class _Session:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls.append(url)
        if "accounts/lookup" in url:
            return _Response('{"id":"112"}')
        if "/statuses" in url:
            return _Response(
                json.dumps(
                    [
                        {
                            "content": (
                                "<p>🪖 Військова історія маленької дівчинки сезон 2 / "
                                "Youjo Senki II (2026)<br>🎙</p>"
                                "<p>◀️  Серія 09 - Екскурсія</p>"
                                '<p>Озвучення - <a href="https://t.me/melvoice/4193">'
                                '<span class="invisible">https://</span>'
                                '<span class="">t.me/melvoice/4193</span></a></p>'
                            )
                        }
                    ]
                )
            )
        if url == "https://t.me/melvoice/4193":
            return _Response(
                '<meta property="og:description" content="Серія 09\n'
                'Військова історія маленької дівчинки сезон 2 / Youjo Senki II (2026)">'
            )
        return _Response("", status=404)


@pytest.mark.asyncio
async def test_channel_client_links_only_a_confirmed_public_post() -> None:
    session = _Session()
    client = MelvoiceChannelClient(session=session)  # type: ignore[arg-type]
    rows = await client.attach(
        [
            {
                "title": "Військова історія маленької дівчинки сезон 2",
                "title_ukrainian": "Військова історія маленької дівчинки сезон 2",
                "title_english": "Youjo Senki II",
                "episode": 9,
                "kind": "dub",
                "url": "https://mikai.me/anime/11-test-title",
            },
            {
                "title": "Інший тайтл",
                "title_ukrainian": "Інший тайтл",
                "episode": 1,
                "kind": "dub",
                "url": "https://mikai.me/anime/12-other-title",
            },
        ]
    )
    assert rows[0]["telegram_url"] == "https://t.me/melvoice/4193"
    assert rows[0]["video_url"] == "https://t.me/melvoice/4193"
    assert "telegram_url" not in rows[1]
    assert all("t.me/c/" not in url for url in session.calls)
    assert all("/s/melvoice" not in url for url in session.calls)
    assert all(not url.startswith("https://t.me/melvoice") or url == "https://t.me/melvoice/4193" for url in session.calls)


def test_multi_episode_announcement_keeps_each_episode() -> None:
    rows = parse_release_posts(
        "Перекур за супермаркетом з тобою | Super no Ura de Yani Suu Futari (2026) "
        "Серія 11 Озвучення - https://t.me/melvoice/4182 "
        "Серія 12 Озвучення - https://t.me/melvoice/4184 Субтитри - https://t.me/melvoice/4185"
    )
    assert [row["episode"] for row in rows] == [11, 12]
    assert parse_release_post(
        "Перекур за супермаркетом з тобою | Super no Ura de Yani Suu Futari (2026) "
        "Серія 11 Озвучення - https://t.me/melvoice/4182 "
        "Серія 12 Озвучення - https://t.me/melvoice/4184"
    )["episode"] == 12
    assert titles_close("Перекур за супермаркетом з тобою", "Перекури за супермаркетом")
    matched = pick_mikai_match(
        {
            "title": "Військова історія маленької дівчинки сезон 2",
            "title_english": "Youjo Senki II",
        },
        [
            {
                "title": "Військова історія маленької дівчинки",
                "title_english": "Saga of Tanya the Evil",
                "title_original": "Youjo Senki",
            },
            {
                "title": "Військова історія маленької дівчинки сезон 2",
                "title_english": "Saga of Tanya the Evil Season 2",
                "title_original": "Youjo Senki II",
            },
        ],
    )
    assert matched is not None
    assert matched["title_original"] == "Youjo Senki II"
    assert (
        pick_mikai_match(
            {
                "title": "Військова історія маленької дівчинки сезон 2",
                "title_english": "Youjo Senki II",
            },
            [
                {
                    "title": "Військова історія маленької дівчинки",
                    "title_english": "Saga of Tanya the Evil",
                    "title_original": "Youjo Senki",
                }
            ],
        )
        is None
    )
    film = parse_release_post(
        "Повнометражний фільм Вайолет Еверґарден: Вічність і Автозапам'ятовуюча лялька / "
        "#Violet Evergarden: Eternity and the Auto Memory Doll 🎙 "
        "Озвучення - https://t.me/melvoice/3987 "
        "Субтитри - https://t.me/melvoice/3988"
    )
    assert film is not None
    assert film["episode"] is None
    assert film["title_english"].startswith("Violet Evergarden")
    assert film["dub_url"] == "https://t.me/melvoice/3987"
    atri = parse_release_post(
        "Атрі: Мої дорогі миті / Atri: My Dear Moments (2024) 🎙04 - Чи мріють гуманоїди "
        "Субтитри - https://t.me/melvoice/3689"
    )
    assert atri is not None
    assert atri["episode"] == 4
    assert atri["sub_url"] == "https://t.me/melvoice/3689"
    assert post_confirms_release(
        "◀️ (Озвучення) 12 - Я повернулася\n\nНазва аніме:\n"
        "Синій Архів / Blue Archive the Animation\nПошук по теґу: #Archive_DUB",
        {
            "title": "Синій Архів",
            "title_ukrainian": "Синій Архів",
            "title_english": "Blue Archive the Animation",
            "episode": 12,
        },
    )
    assert post_confirms_release(
        "◀️ (Озвучення) Вайолет Еверґарден: Вічність і Автозапам'ятовуюча лялька\n"
        "Епізод 13",
        {
            "title": "Вайолет Еверґарден: Вічність і Автозапам'ятовуюча лялька",
            "title_ukrainian": "Вайолет Еверґарден: Вічність і Автозапам'ятовуюча лялька",
            "episode": None,
        },
    )
    nokotan = parse_release_post(
        "Моя подруга-оленичка Нокотан / Shikanoko Nokonoko Koshitantan (2024) "
        "◀️ 12 - Прощавай "
        "Дивитися в PeerTube: Озвучення - https://peertube.in.ua/w/9Mba9gT4UuHn6ZwbkWXq6U "
        "Субтитри - https://peertube.in.ua/w/uNUPucidPdPU9sJHkNgjV6 "
        "Озвучення - https://t.me/melvoice/3736"
    )
    assert nokotan is not None
    assert nokotan["dub_video"] == "https://peertube.in.ua/w/9Mba9gT4UuHn6ZwbkWXq6U"
    glued = parse_release_post(
        "Моя подруга-оленичка Нокотан / Shikanoko Nokonoko Koshitantan (2024) "
        "◀️ 12 - Прощавай "
        "Озвучення - https://peertube.in.ua/w/9Mba9gT4UuHn6ZwbkWXq6U"
        "Cубтитри - https://peertube.in.ua/w/uNUPucidPdPU9sJHkNgjV6"
        "Озвучення - https://t.me/melvoice/3736"
    )
    assert glued is not None
    assert glued["dub_video"] == "https://peertube.in.ua/w/9Mba9gT4UuHn6ZwbkWXq6U"


class _PostSession:
    def __init__(self, *, fail_lookup: bool = False) -> None:
        self.fail_lookup = fail_lookup
        self.calls: list[str] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls.append(url)
        if self.fail_lookup:
            return _Response("", status=503)
        if "accounts/lookup" in url:
            return _Response('{"id":"112"}')
        if "/statuses" in url:
            return _Response(
                json.dumps(
                    [
                        {
                            "id": "8",
                            "created_at": "2026-12-14T18:26:01Z",
                            "content": (
                                "Військова історія маленької дівчинки сезон 2 / Youjo Senki II (2026) "
                                "Серія 09 Озвучення - https://t.me/melvoice/4193"
                            ),
                        },
                        {
                            "id": "7",
                            "created_at": "2026-11-07T19:50:37Z",
                            "content": (
                                "Перекур за супермаркетом з тобою | Super no Ura de Yani Suu Futari (2026) "
                                "Серія 11 Озвучення - https://t.me/melvoice/4182 "
                                "Серія 12 Озвучення - https://t.me/melvoice/4184"
                            ),
                        },
                        {"content": "<p>Каталог оновлено</p>", "created_at": "2026-11-30T20:48:58Z", "id": "9"},
                    ]
                )
            )
        if url == "https://t.me/melvoice/4193":
            return _Response(
                '<meta property="og:description" content="Серія 09 Військова історія маленької дівчинки сезон 2 / Youjo Senki II (2026) Дивитися на сайті: peertube.in.ua">'
            )
        if url == "https://t.me/melvoice/4184":
            return _Response(
                '<meta property="og:description" content="Серія 12 Перекур за супермаркетом з тобою / Super no Ura de Yani Suu Futari (2026)">'
            )
        if "peertube.in.ua/api/v1/search/videos" in url:
            return _Response(
                json.dumps(
                    {
                        "data": [
                            {
                                "name": "(Серія 09) Військова історія маленької дівчинки сезон 2",
                                "url": "https://peertube.in.ua/videos/watch/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                            }
                        ]
                    }
                )
            )
        return _Response("", status=404)


@pytest.mark.asyncio
async def test_post_list_uses_post_dates_and_skips_non_releases() -> None:
    client = MelvoiceChannelClient(session=_PostSession())  # type: ignore[arg-type]
    rows = await client.latest_post_releases(limit=8)
    assert rows is not None
    assert [row["title"] for row in rows] == [
        "Військова історія маленької дівчинки сезон 2",
        "Перекур за супермаркетом з тобою",
    ]
    assert rows[0]["added_at"] == "2026-12-14T18:26:01Z"
    assert rows[0]["episode"] == 9
    assert rows[0]["video_url"].startswith("https://peertube.in.ua/")
    assert rows[1]["episode"] == 12
    assert rows[1]["telegram_url"] == "https://t.me/melvoice/4184"
    assert "video_url" not in rows[1]


@pytest.mark.asyncio
async def test_post_list_returns_none_when_the_source_is_unavailable() -> None:
    client = MelvoiceChannelClient(session=_PostSession(fail_lookup=True))  # type: ignore[arg-type]
    assert await client.latest_post_releases(limit=5) is None
