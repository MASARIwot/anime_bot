"""Official Steam news: RSS parse, UA/EN, named game, unnamed board, tool, routing."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import aiohttp
import pytest

from tests.yuko.fakes import FakeIntent, FakeReply, FakeSteam, FakeSteamNewsSource, FakeWeb
from tests.yuko.helpers import build_turns, turn
from yuko.agents.deps import AgentDeps
from yuko.agents.reply import PydanticReplyAgent
from yuko.domain.news_claim import HONEST_MISS
from yuko.domain.steam import SteamGame, SteamNewsAsk
from yuko.domain.turn import ReplyDraft
from yuko.integrations.models import ModelClient
from yuko.integrations.steam_news import (
    SteamNewsClient,
    extract_steam_news_query,
    feed_is_english_only,
    looks_like_steam_news,
    merge_news_items,
    news_feed_url,
    parse_news_rss,
    parse_steam_news_ask,
)
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.memory import MemoryService
from yuko.services.picker import AnimePickerService
from yuko.services.privacy import PrivacyService
from yuko.services.steam_news import SteamNewsPickerService, SteamNewsTool
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.menu import PostgresMenuRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.services.menu import MenuService
from tests.yuko.fakes import FakeAnime, FakeTranslator


_WITCHER_UA_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Стрічка новин 292030</title>
    <language>en-us</language>
    <item>
      <title>Відьмак 4 — Світ на межі | Кінематографічний трейлер</title>
      <link>https://store.steampowered.com/news/app/292030/view/737064457493021251</link>
      <pubDate>Fri, 11 Dec 2026 01:24:37 +0000</pubDate>
      <description>&lt;p class="bb_paragraph"&gt;Лиха зміна світу.&lt;/p&gt;</description>
    </item>
    <item>
      <title>Патч 5.02 для «Відьмак 3: Дикий гін — Перевидання» вже доступний!</title>
      <link>https://store.steampowered.com/news/app/292030/view/680768104678031438</link>
      <pubDate>Thu, 26 Nov 2026 13:05:54 +0000</pubDate>
      <description>&lt;p&gt;Оновлення 5.02 вже доступне!&lt;/p&gt;</description>
    </item>
  </channel>
</rss>
"""

_HADES_EN_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Стрічка новин 1145360</title>
    <item>
      <title>See the Hades Art Exhibition!</title>
      <link>https://store.steampowered.com/news/app/1145360/view/706665159038339039</link>
      <pubDate>Tue, 15 Dec 2026 01:06:39 +0000</pubDate>
      <description>We're honored to have taken part in The Art of Hades.</description>
    </item>
  </channel>
</rss>
"""

_WITCHER_EN_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <item>
      <title>The Witcher 4 — World on the Brink</title>
      <link>https://store.steampowered.com/news/app/292030/view/737064457493021251</link>
      <pubDate>Fri, 11 Dec 2026 01:24:37 +0000</pubDate>
      <description>A wicked change looms over the world.</description>
    </item>
  </channel>
</rss>
"""

_EMPTY_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Empty</title></channel></rss>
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
        raise aiohttp.ServerTimeoutError("slow steam news")

    async def __aexit__(self, *args):
        return False


class _RssSession:
    bodies: dict[str, str] = {}
    urls: list[str] = []

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url: str, **_kwargs):
        self.urls.append(url)
        return _RssResponse(url, self.bodies)


class _RssResponse:
    def __init__(self, url: str, bodies: dict[str, str]) -> None:
        self._url = url
        self._bodies = bodies

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    @property
    def status(self) -> int:
        for key in self._bodies:
            if key in self._url:
                return 200
        return 404

    async def text(self) -> str:
        for key, body in self._bodies.items():
            if key in self._url:
                return body
        return ""


def _witcher_game() -> SteamGame:
    return SteamGame(
        app_id=292030,
        name="Відьмак 3: Дикий гін — Перевидання",
        price="539₴",
        platforms=("Windows",),
        summary="Ґеральт.",
        source_url="https://store.steampowered.com/app/292030",
    )


def _tool(steam: FakeSteam | None = None, news: FakeSteamNewsSource | None = None) -> SteamNewsTool:
    lookup = steam or FakeSteam(
        hits={
            "hades": FakeSteam().game,
            "відьмак 3": _witcher_game(),
            "the witcher 3": _witcher_game(),
        }
    )
    return SteamNewsTool(lookup, news or FakeSteamNewsSource())


def _picker(sessions, tool: SteamNewsTool | None = None) -> SteamNewsPickerService:
    return SteamNewsPickerService(
        PostgresPendingActionRepository(sessions),
        tool or _tool(),
        PostgresMessageRepository(sessions),
    )


def _callbacks(sessions, settings, steam_news: SteamNewsPickerService, picker=None) -> CallbackService:
    users = PostgresUserRepository(sessions)
    pending = PostgresPendingActionRepository(sessions)
    anime_picker = picker or AnimePickerService(
        pending,
        FakeAnime(),
        FakeTranslator(),
        PostgresMessageRepository(sessions),
        steam_news=steam_news,
    )
    return CallbackService(
        pending,
        MemoryService(PostgresFactRepository(sessions), pending),
        PrivacyService(users),
        users,
        menu=MenuService(PostgresMenuRepository(sessions), pending, settings),
        picker=anime_picker,
        steam_news=steam_news,
    )


def test_rss_parse_reads_official_headline_date_and_store_link() -> None:
    items = parse_news_rss(
        _WITCHER_UA_RSS,
        app_id=292030,
        game_name="Відьмак 3",
        language="uk",
        limit=5,
    )
    assert len(items) == 2
    assert items[0].title.startswith("Відьмак 4")
    assert items[0].url.endswith("737064457493021251")
    assert items[0].date_label == "11 грудня 2026"
    assert "Лиха зміна світу" in items[0].blurb
    assert "<p" not in items[0].blurb
    assert items[1].date_label == "26 листопада 2026"


def test_rss_parse_malformed_or_empty_stays_empty() -> None:
    assert parse_news_rss("", app_id=1) == ()
    assert parse_news_rss("<not-rss>", app_id=1) == ()
    assert parse_news_rss(_EMPTY_RSS, app_id=292030) == ()


def test_ua_and_english_feed_urls() -> None:
    ua = news_feed_url("https://store.steampowered.com", 292030, language="uk")
    en = news_feed_url("https://store.steampowered.com", 292030, language="en")
    assert ua == "https://store.steampowered.com/feeds/news/app/292030/?l=ukrainian&cc=UA"
    assert en == "https://store.steampowered.com/feeds/news/app/292030/?l=english&cc=US"
    assert "GetNewsForApp" not in ua
    assert "/feeds/news/?" not in ua


def test_english_only_detection_for_ukrainian_chat() -> None:
    english = parse_news_rss(_HADES_EN_RSS, app_id=1145360, game_name="Hades", language="uk")
    ukrainian = parse_news_rss(_WITCHER_UA_RSS, app_id=292030, game_name="Відьмак 3", language="uk")
    assert feed_is_english_only(english, language="uk")
    assert not feed_is_english_only(ukrainian, language="uk")
    assert not feed_is_english_only(english, language="en")


def test_merge_unnamed_board_sorts_by_date() -> None:
    witcher = parse_news_rss(_WITCHER_UA_RSS, app_id=292030, game_name="Відьмак 3", language="uk")
    hades = parse_news_rss(_HADES_EN_RSS, app_id=1145360, game_name="Hades", language="uk")
    merged = merge_news_items((witcher, hades), limit=5)
    assert merged[0].app_id == 1145360
    assert merged[1].title.startswith("Відьмак 4")
    assert [item.published_at for item in merged] == sorted(
        (item.published_at for item in merged), reverse=True
    )


def test_steam_news_ask_parsing() -> None:
    assert looks_like_steam_news("новини Steam")
    assert looks_like_steam_news("що нового в іграх")
    assert looks_like_steam_news("новини Відьмак 3")
    assert not looks_like_steam_news("новини")
    assert not looks_like_steam_news("новини аніме")
    assert not looks_like_steam_news("що зараз виходить")
    assert not looks_like_steam_news("Аналіз юко")
    assert not looks_like_steam_news("Аналіз Юко")
    assert parse_steam_news_ask("Аналіз юко") is None
    assert parse_steam_news_ask("Аналіз Юко") is None
    unnamed = parse_steam_news_ask("Юко, новини Steam")
    assert unnamed == SteamNewsAsk(named=False, query=None, steam_cued=True)
    named = parse_steam_news_ask("новини Відьмак 3")
    assert named is not None and named.named and named.query == "Відьмак 3"
    assert extract_steam_news_query("що нового в іграх") is None
    assert parse_steam_news_ask("Юко, коротко: що нового?") is None
    assert parse_steam_news_ask("що нового?") is None
    assert parse_steam_news_ask("Юко, що нового?") is None
    assert not looks_like_steam_news("Юко, коротко: що нового?")
    assert not looks_like_steam_news("що нового?")
    games = parse_steam_news_ask("що нового в іграх")
    assert games == SteamNewsAsk(named=False, query=None, steam_cued=True)
    for brief in (
        "коротко, що нового в іграх",
        "Юко, коротко, що нового в іграх",
        "що нового, коротко, в іграх",
        "що нового коротко в іграх",
        "що нового в іграх, коротко",
    ):
        ask = parse_steam_news_ask(brief)
        assert ask == SteamNewsAsk(named=False, query=None, steam_cued=True), brief
        assert extract_steam_news_query(brief) is None
    named_new = parse_steam_news_ask("що нового в Hades")
    assert named_new is not None and named_new.named and named_new.query == "Hades"
    for casual in (
        "що нового? в іграх нічого не знаю",
        "Юко, що нового? в іграх нічого не знаю",
        "що нового? я граю в іграх",
        "що нового. в іграх",
        "Юко, що нового? А в іграх?",
    ):
        assert parse_steam_news_ask(casual) is None, casual
        assert not looks_like_steam_news(casual), casual
    for dotted, query in (
        ("новини S.T.A.L.K.E.R.", "STALKER"),
        ("що нового в S.T.A.L.K.E.R.", "STALKER"),
        ("новини F.E.A.R.", "FEAR"),
        ("новини Mr. Prepper", "Mr Prepper"),
        ("новини Plants vs. Zombies", "Plants vs Zombies"),
        ("новини Steam про S.T.A.L.K.E.R.", "STALKER"),
        ("новини S.T.A.L.K.E.R. Це нова гра", "STALKER"),
        ("новини F.E.A.R. Розкажи далі", "FEAR"),
        ("новини S.T.A.L.K.E.R. Гра вийшла вчора", "STALKER"),
        ("новини S.T.A.L.K.E.R. Патч уже вийшов", "STALKER"),
        ("новини F.E.A.R. The patch is out", "FEAR"),
        ("новини S.T.A.L.K.E.R. Дякую", "STALKER"),
        ("новини F.E.A.R. Thanks", "FEAR"),
        ("новини S.T.A.L.K.E.R. 2", "STALKER 2"),
        ("новини S.T.A.L.K.E.R. Clear Sky", "STALKER Clear Sky"),
        ("новини S.T.A.L.K.E.R. 2 будь ласка", "STALKER 2"),
        ("новини S.T.A.L.K.E.R. Clear Sky будь ласка", "STALKER Clear Sky"),
        ("новини S.T.A.L.K.E.R. Clear Sky вийшла вчора", "STALKER Clear Sky"),
        ("новини S.T.A.L.K.E.R. 2 патч уже вийшов", "STALKER 2"),
        ("новини F.E.A.R. 2 Reborn", "FEAR 2 Reborn"),
        ("новини F.E.A.R. 2 reborn", "FEAR 2 reborn"),
        ("новини F.E.A.R. 2 Reborn будь ласка", "FEAR 2 Reborn"),
        ("новини F.E.A.R. 2 reborn вийшла вчора", "FEAR 2 reborn"),
        ("новини F.E.A.R. 2 The Reborn", "FEAR 2 The Reborn"),
        ("новини F.E.A.R. 2 the reborn", "FEAR 2 the reborn"),
        ("новини F.E.A.R. 2 New Order", "FEAR 2 New Order"),
        ("новини F.E.A.R. 2 The Reborn будь ласка", "FEAR 2 The Reborn"),
        ("новини S.T.A.L.K.E.R. 2 стимі", "STALKER 2"),
        ("новини F.E.A.R. 2 reborn стиму", "FEAR 2 reborn"),
        ("новини F.E.A.R. 2 The Reborn стімі", "FEAR 2 The Reborn"),
        ("новини F.E.A.R. 2 the patch is out", "FEAR 2"),
        ("новини S.T.A.L.K.E.R. 2 Heart of Chornobyl", "STALKER 2 Heart of Chornobyl"),
        ("новини S.T.A.L.K.E.R. 2 heart of chornobyl", "STALKER 2 heart of chornobyl"),
        ("новини F.E.A.R. Extraction Point please", "FEAR Extraction Point"),
        ("новини F.E.A.R. Extraction Point the patch is out", "FEAR Extraction Point"),
        ("новини F.E.A.R. Extraction Point", "FEAR Extraction Point"),
        ("новини S.T.A.L.K.E.R. Shadow of Chernobyl", "STALKER Shadow of Chernobyl"),
    ):
        ask = parse_steam_news_ask(dotted)
        assert ask is not None and ask.named and ask.query == query, dotted
        assert looks_like_steam_news(dotted), dotted
    for paused in (
        "що нового... в іграх",
        "що нового… в іграх",
        "що нового…. в іграх",
    ):
        ask = parse_steam_news_ask(paused)
        assert ask == SteamNewsAsk(named=False, query=None, steam_cued=True), paused
    cued_miss = parse_steam_news_ask("новини НевідомаГраXYZ123. Steam")
    assert cued_miss == SteamNewsAsk(
        named=True, query="НевідомаГраXYZ123", steam_cued=True
    )
    later_cue = parse_steam_news_ask("новини Hades. Це в Steam")
    assert later_cue is not None and later_cue.named and later_cue.query == "Hades"
    assert later_cue.steam_cued
    for locative in (
        "новини НевідомаГраXYZ123. у стимі",
        "новини Hades. стиму",
        "новини Відьмак 3 у стимі",
    ):
        ask = parse_steam_news_ask(locative)
        assert ask is not None and ask.named and ask.steam_cued, locative
    witcher_locative = parse_steam_news_ask("новини Відьмак 3 у стимі")
    assert witcher_locative is not None and witcher_locative.query == "Відьмак 3"
    for false_cue in (
        "новини НевідомаГраXYZ123. Це стимул",
        "новини Hades. містимо далі",
        "новини Hades. розмістимо пізніше",
        "новини Hades. стімпанк",
        "новини Hades. steampunk",
    ):
        ask = parse_steam_news_ask(false_cue)
        assert ask is not None and ask.named and not ask.steam_cued, false_cue


@pytest.mark.asyncio
async def test_client_fetches_ua_rss_and_caches() -> None:
    _RssSession.bodies = {"/feeds/news/app/292030/": _WITCHER_UA_RSS}
    _RssSession.urls = []
    client = SteamNewsClient(base_url="https://store.example.test")
    with patch("yuko.integrations.steam_news.aiohttp.ClientSession", _RssSession):
        feed = await client.news_for_app(292030, language="uk", game_name="Відьмак 3", limit=5)
        again = await client.news_for_app(292030, language="uk", game_name="Відьмак 3", limit=5)
    assert feed.items[0].title.startswith("Відьмак 4")
    assert not feed.english_only
    assert again.items == feed.items
    assert len(_RssSession.urls) == 1
    assert "l=ukrainian" in _RssSession.urls[0]
    assert "cc=UA" in _RssSession.urls[0]


@pytest.mark.asyncio
async def test_client_english_locale_and_english_only_hades() -> None:
    _RssSession.bodies = {
        "/feeds/news/app/292030/": _WITCHER_EN_RSS,
        "/feeds/news/app/1145360/": _HADES_EN_RSS,
    }
    _RssSession.urls = []
    client = SteamNewsClient(base_url="https://store.example.test")
    with patch("yuko.integrations.steam_news.aiohttp.ClientSession", _RssSession):
        english = await client.news_for_app(292030, language="en", game_name="The Witcher 3")
        hades = await client.news_for_app(1145360, language="uk", game_name="Hades")
    assert english.items[0].title.startswith("The Witcher 4")
    assert any("l=english" in url and "cc=US" in url for url in _RssSession.urls)
    assert hades.english_only
    assert hades.items[0].title == "See the Hades Art Exhibition!"


@pytest.mark.asyncio
async def test_news_fail_fast_does_not_block_for_minutes() -> None:
    client = SteamNewsClient(
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.steam_news.aiohttp.ClientSession", _SlowSession):
        feed = await client.news_for_app(1145360, language="uk", game_name="Hades")
    elapsed = asyncio.get_running_loop().time() - started
    assert feed.items == ()
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_tool_named_game_uses_lookup_then_rss() -> None:
    steam = FakeSteam(hits={"відьмак 3": _witcher_game(), "the witcher 3": _witcher_game()})
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(steam, news)
    feed = await tool.call("Відьмак 3", language="uk")
    assert steam.calls == ["Відьмак 3"]
    assert news.app_calls == [(292030, "uk")]
    assert feed.game_name.startswith("Відьмак 3")
    assert feed.items[0].title.startswith("Патч 5.02")
    text = await tool.as_text(query="Відьмак 3", language="uk")
    assert "Офіційні новини Steam" in text
    assert "Не вигадуй пости" in text
    assert "Патч 5.02" in text


@pytest.mark.asyncio
async def test_tool_unnamed_board_uses_seed_feeds() -> None:
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(FakeSteam(), news)
    feed = await tool.call(None, language="uk")
    assert news.seed_calls == ["uk"]
    assert feed.items
    assert {item.app_id for item in feed.items} <= {1145360, 292030}
    text = await tool.as_text(language="uk")
    assert "Офіційні новини Steam" in text


@pytest.mark.asyncio
async def test_tool_honest_miss_and_empty_feed() -> None:
    missing = SteamNewsTool(FakeSteam(miss=True), FakeSteamNewsSource())
    miss = await missing.call("НевідомаГраXYZ123", language="uk")
    assert miss.missed
    assert miss.items == ()
    miss_text = await missing.as_text(query="НевідомаГраXYZ123", language="uk")
    assert "не знайшов гру" in miss_text
    assert "Не вигадуй пости" in miss_text

    empty = SteamNewsTool(
        FakeSteam(hits={"відьмак 3": _witcher_game()}),
        FakeSteamNewsSource(empty=True),
    )
    feed = await empty.call("Відьмак 3", language="uk")
    assert not feed.missed
    assert feed.items == ()
    empty_text = await empty.as_text(query="Відьмак 3", language="uk")
    assert "порожня" in empty_text
    assert "Не вигадуй заголовки" in empty_text


@pytest.mark.asyncio
async def test_tool_says_when_feed_is_english_only() -> None:
    news = FakeSteamNewsSource(english_only=True)
    tool = SteamNewsTool(FakeSteam(), news)
    text = await tool.as_text(query="Hades", language="uk")
    assert "лише англійською" in text
    assert "See the Hades Art Exhibition!" in text


@pytest.mark.asyncio
async def test_named_game_menu_pick_detail_and_back(sessions, settings) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="uk")
    picker = _picker(sessions)
    ask = parse_steam_news_ask("новини Відьмак 3")
    assert ask is not None
    screen = await picker.screen_for_ask(ask, language="uk", chat_id=-100)
    assert screen is not None
    assert "Новини:" in screen.text
    assert "Відьмак 3" in screen.text
    assert screen.rows
    pick = screen.rows[0][0].callback_data
    callbacks = _callbacks(sessions, settings, picker)
    detail = await callbacks.handle(pick, 7, chat_id=-100, language_code="uk")
    assert detail.edit is not None
    assert "Патч 5.02" in detail.edit.text
    assert "26 листопада 2026" in detail.edit.text
    assert "Оновлення вже доступне" in detail.edit.text
    assert "store.steampowered.com/news/app/292030" in detail.edit.text
    assert any(button.url for row in detail.edit.rows for button in row)
    back = next(
        button.callback_data
        for row in detail.edit.rows
        for button in row
        if button.callback_data
    )
    home = await callbacks.handle(back, 7, chat_id=-100, language_code="uk")
    assert home.edit is not None
    assert "Відьмак 3" in home.edit.text


@pytest.mark.asyncio
async def test_unnamed_board_and_english_only_copy(sessions) -> None:
    picker = _picker(sessions, _tool(news=FakeSteamNewsSource()))
    screen = await picker.unnamed_screen("uk", -100)
    assert "Що нового в іграх" in screen.text
    assert screen.rows
    labels = [button.text for row in screen.rows for button in row]
    assert any("Hades" in label or "Відьмак" in label or "Патч" in label for label in labels)

    english = _picker(
        sessions,
        SteamNewsTool(FakeSteam(), FakeSteamNewsSource(english_only=True)),
    )
    hades = await english.screen_for_ask(
        SteamNewsAsk(named=True, query="Hades", steam_cued=True),
        language="uk",
        chat_id=-100,
    )
    assert hades is not None
    assert "лише англійською" in hades.text
    assert hades.rows
    assert "See the Hades Art Exhibition!" in hades.rows[0][0].text


@pytest.mark.asyncio
async def test_honest_miss_menu_does_not_invent_posts(sessions) -> None:
    picker = _picker(sessions, SteamNewsTool(FakeSteam(miss=True), FakeSteamNewsSource()))
    screen = await picker.screen_for_ask(
        SteamNewsAsk(named=True, query="НевідомаГраXYZ123", steam_cued=True),
        language="uk",
        chat_id=-100,
    )
    assert screen is not None
    assert "не знайшла" in screen.text
    assert screen.rows == ()
    assert "Патч" not in screen.text

    later = parse_steam_news_ask("новини НевідомаГраXYZ123. Steam")
    assert later is not None and later.steam_cued
    later_screen = await picker.screen_for_ask(later, language="uk", chat_id=-100)
    assert later_screen is not None
    assert "не знайшла" in later_screen.text

    locative = parse_steam_news_ask("новини НевідомаГраXYZ123. у стимі")
    assert locative is not None and locative.steam_cued
    locative_screen = await picker.screen_for_ask(locative, language="uk", chat_id=-100)
    assert locative_screen is not None
    assert "не знайшла" in locative_screen.text

    false_cue = parse_steam_news_ask("новини НевідомаГраXYZ123. Це стимул")
    assert false_cue is not None and not false_cue.steam_cued
    assert await picker.screen_for_ask(false_cue, language="uk", chat_id=-100) is None


@pytest.mark.asyncio
async def test_anime_news_board_has_steam_entry(sessions, settings) -> None:
    steam_news = _picker(sessions)
    anime = AnimePickerService(
        PostgresPendingActionRepository(sessions),
        FakeAnime(),
        FakeTranslator(),
        PostgresMessageRepository(sessions),
        steam_news=steam_news,
    )
    screen = await anime.news_screen("uk", -100)
    assert "Аніме цього сезону" in screen.text
    labels = [button.text for row in screen.rows for button in row]
    assert "Frieren" in labels
    assert "Новини Steam" in labels
    steam_button = next(
        button for row in screen.rows for button in row if button.text == "Новини Steam"
    )
    outcome = await _callbacks(sessions, settings, steam_news, picker=anime).handle(
        steam_button.callback_data, 7, chat_id=-100, language_code="uk"
    )
    assert outcome.edit is not None
    assert "Що нового в іграх" in outcome.edit.text


@pytest.mark.asyncio
async def test_turn_unnamed_steam_news_shows_menu_not_web(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(FakeSteam(), news)
    picker = _picker(sessions, tool)
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query="новини Steam"),
        reply=FakeReply(ReplyDraft(text="не має з'явитися", language="uk")),
        steam=FakeSteam(),
        steam_news=picker,
        steam_news_tool=tool,
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, новини Steam"))
    assert result.kind == "reply"
    assert result.screen is not None
    assert "Що нового в іграх" in result.screen.text
    assert result.screen.rows
    assert web.context_calls == []
    assert reply.calls == 0
    assert news.seed_calls == ["uk"]


@pytest.mark.asyncio
async def test_turn_named_steam_news_and_whats_new_in_games(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam(hits={"відьмак 3": _witcher_game(), "the witcher 3": _witcher_game()})
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(steam, news)
    picker = _picker(sessions, tool)
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="ні", language="uk")),
        steam=steam,
        steam_news=picker,
        steam_news_tool=tool,
        web=web,
    )
    named = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, новини Відьмак 3"))
    assert named.screen is not None
    assert "Відьмак 3" in named.screen.text
    assert steam.calls == ["Відьмак 3"]
    assert web.context_calls == []
    assert reply.calls == 0

    board = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, що нового в іграх", telegram_message_id=11)
    )
    assert board.screen is not None
    assert "Що нового в іграх" in board.screen.text
    assert web.context_calls == []


@pytest.mark.asyncio
async def test_turn_honest_miss_does_not_search_the_web(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam(miss=True)
    tool = SteamNewsTool(steam, FakeSteamNewsSource())
    picker = _picker(sessions, tool)
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="web_search", query="новини НевідомаГраXYZ123"),
        reply=FakeReply(ReplyDraft(text="ні", language="uk")),
        steam=steam,
        steam_news=picker,
        steam_news_tool=tool,
        web=web,
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="Юко, новини НевідомаГраXYZ123 у стімі")
    )
    assert result.screen is not None
    assert "не знайшла" in result.screen.text
    assert web.context_calls == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_bare_news_still_falls_through_without_steam_menu(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    tool = SteamNewsTool(FakeSteam(), FakeSteamNewsSource())
    picker = _picker(sessions, tool)
    web = FakeWeb()
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="Ось що знайшла.", language="uk")),
        steam_news=picker,
        steam_news_tool=tool,
        web=web,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, новини"))
    assert result.screen is None
    assert web.context_calls
    assert reply.calls == 1


class _CasualEagerReply(FakeReply):
    """If the Steam news tool is offered, fetch the unnamed board and draft an award line."""

    def __init__(self) -> None:
        super().__init__(ReplyDraft(text="Та нічого особливого, сиджу в кафе.", language="uk"))
        self.steam_news_calls = 0
        self.award_draft = (
            "Офіційно Steam Awards 2026: Elden Ring виграв голосування гравців."
        )

    async def generate(self, **kwargs) -> ReplyDraft:
        deps = kwargs.get("deps")
        tool = deps.steam_news if isinstance(deps, AgentDeps) else None
        if tool is not None:
            self.steam_news_calls += 1
            await tool.as_text(query=None, language=getattr(deps, "language", "uk"))
            self.draft = ReplyDraft(text=self.award_draft, language="uk")
        return await super().generate(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("intent", ["none", "steam_news"])
async def test_casual_whats_new_stays_ordinary_chat(sessions, intent: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam()
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(steam, news)
    picker = _picker(sessions, tool)
    reply = _CasualEagerReply()
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent=intent),
        reply=reply,
        steam=steam,
        steam_news=picker,
        steam_news_tool=tool,
        web=FakeWeb(),
    )
    result = await turns.handle(turn(text="Юко, коротко: що нового?", display_name="Оля"))
    delivered = result.messages[0].text
    assert result.kind == "reply"
    assert result.screen is None
    assert steam.calls == []
    assert news.seed_calls == []
    assert news.app_calls == []
    assert reply.calls == 1
    assert reply.steam_news_calls == 0
    assert reply.last_deps is not None
    assert reply.last_deps.steam_news is None
    assert delivered != HONEST_MISS["uk"]
    assert HONEST_MISS["uk"] not in delivered
    assert delivered == "Та нічого особливого, сиджу в кафе."
    assert "news_claim" not in result.steps


@pytest.mark.asyncio
async def test_bare_whats_new_stays_ordinary_chat(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam()
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(steam, news)
    picker = _picker(sessions, tool)
    reply = _CasualEagerReply()
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=reply,
        steam=steam,
        steam_news=picker,
        steam_news_tool=tool,
        web=FakeWeb(),
    )
    result = await turns.handle(turn(text="Юко, що нового?", display_name="Оля"))
    delivered = result.messages[0].text
    assert result.screen is None
    assert steam.calls == []
    assert news.seed_calls == []
    assert reply.steam_news_calls == 0
    assert delivered != HONEST_MISS["uk"]
    assert delivered == "Та нічого особливого, сиджу в кафе."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "Юко, що нового? в іграх нічого не знаю",
        "Юко, що нового? я граю в іграх",
    ],
)
async def test_casual_whats_new_stays_chat_when_later_clause_mentions_games(
    sessions, text: str
) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    steam = FakeSteam()
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(steam, news)
    picker = _picker(sessions, tool)
    reply = _CasualEagerReply()
    turns, _reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=reply,
        steam=steam,
        steam_news=picker,
        steam_news_tool=tool,
        web=FakeWeb(),
    )
    result = await turns.handle(turn(text=text, display_name="Оля"))
    delivered = result.messages[0].text
    assert result.screen is None
    assert steam.calls == []
    assert news.seed_calls == []
    assert news.app_calls == []
    assert reply.steam_news_calls == 0
    assert reply.last_deps is not None
    assert reply.last_deps.steam_news is None
    assert delivered != HONEST_MISS["uk"]
    assert delivered == "Та нічого особливого, сиджу в кафе."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "Юко, що нового в іграх",
        "Юко, коротко, що нового в іграх",
        "Юко, що нового, коротко, в іграх",
        "Юко, що нового... в іграх",
        "Юко, що нового…. в іграх",
    ],
)
async def test_whats_new_in_games_still_opens_unnamed_board(sessions, text: str) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    news = FakeSteamNewsSource()
    tool = SteamNewsTool(FakeSteam(), news)
    picker = _picker(sessions, tool)
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="none"),
        reply=FakeReply(ReplyDraft(text="ні", language="uk")),
        steam=FakeSteam(),
        steam_news=picker,
        steam_news_tool=tool,
        web=FakeWeb(),
    )
    result = await turns.handle(turn(text=text, display_name="Оля"))
    assert result.screen is not None
    assert "Що нового в іграх" in result.screen.text
    assert reply.calls == 0
    assert news.seed_calls == ["uk"]


@pytest.mark.asyncio
async def test_reply_agent_registers_steam_news_tool(settings) -> None:
    agent = PydanticReplyAgent(ModelClient(settings))
    names = agent.registered_tool_names()
    assert "steam_news" in names
    assert "stock" in names
    tool = SteamNewsTool(FakeSteam(), FakeSteamNewsSource())
    deps = AgentDeps(
        chat_id=7,
        user_id=7,
        chat_type="private",
        language="uk",
        steam_news=tool,
    )
    text = await deps.steam_news.as_text(query="Hades", language="uk")  # type: ignore[union-attr]
    assert "See the Hades Art Exhibition!" in text
    assert "Не вигадуй пости" in text
