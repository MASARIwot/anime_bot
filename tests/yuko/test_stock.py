"""MVS-Index public reads: prices, index, digest, stale flag, silent API."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import aiohttp
import pytest

from tests.yuko.fakes import FakeIntent, FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.agents.deps import AgentDeps
from yuko.agents.reply import PydanticReplyAgent
from yuko.domain.stock import looks_like_stock, parse_stock_payload, resolve_stock_ask
from yuko.services.stock import reply_may_fetch_stock
from yuko.domain.turn import ReplyDraft
from yuko.integrations.models import ModelClient
from yuko.integrations.stock import StockApiClient
from yuko.repositories.users import PostgresUserRepository
from yuko.services.stock import StockTool, format_stock_context

_ROOT = Path(__file__).resolve().parents[2]

_MIXED_PRICES = {
    "as_of": "2026-12-23T09:57:15+00:00",
    "session_date": "2026-12-23",
    "currency": None,
    "stale": False,
    "disclaimer": "Demo, not a buy signal.",
    "text": {
        "uk": "Toei Animation (4816.T) закрився на 3445.000000 JPY у сесію 2026-12-23. Демо, не сигнал купувати.",
        "en": "Toei Animation (4816.T) closed at 3445.000000 JPY on session 2026-12-23. Demo, not a buy signal.",
    },
    "items": [],
}

_NFLX = {
    "as_of": "2026-12-23T09:57:15+00:00",
    "session_date": "2026-12-22",
    "currency": "USD",
    "stale": False,
    "disclaimer": "Demo, not a buy signal.",
    "text": {
        "uk": "Netflix (NFLX) закрився на 63.200001 USD у сесію 2026-12-22. Демо, не сигнал купувати.",
        "en": "Netflix (NFLX) closed at 63.200001 USD on session 2026-12-22. Demo, not a buy signal.",
    },
    "items": [{"symbol": "NFLX"}],
}

_INDEX = {
    "as_of": "2026-12-23T09:57:16+00:00",
    "session_date": "2026-12-23",
    "currency": "USD",
    "stale": True,
    "disclaimer": "Demo, not a buy signal.",
    "text": {
        "uk": "Індекс 128.137331 USD у сесію 2026-12-23. Останнє закриття біржі взято з попередньої сесії або курс застарів. Демо, не сигнал купувати.",
        "en": "Index 128.137331 USD on session 2026-12-23. A last close was carried forward or a dated FX rate is stale. Demo, not a buy signal.",
    },
    "value": "128.137331",
}

_DIGEST = {
    "as_of": "2026-12-23T09:57:17+00:00",
    "session_date": "2026-12-23",
    "currency": "USD",
    "stale": True,
    "status": "ready",
    "disclaimer": "Demo, not a buy signal.",
    "text": {
        "uk": "Щоденний дайджест зі збережених даних. Індекс позначений як застарілий. Демо, не сигнал купувати.",
        "en": "Daily digest from stored data. The index is marked stale. Demo, not a buy signal.",
    },
}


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
        raise aiohttp.ServerTimeoutError("slow stock")

    async def __aexit__(self, *args):
        return False


class _ScriptedSession:
    responses: dict[str, tuple[int, object]] = {}
    calls: list[str] = []

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url: str, **_kwargs):
        self.calls.append(url)
        return _ScriptedResponse(url, self.responses)

    def post(self, url: str, **_kwargs):
        raise AssertionError(f"stock client must not POST {url}")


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
        return {"detail": "Not found"}


class FakeStockReader:
    def __init__(self, snapshots: dict[str, object] | None = None) -> None:
        self.snapshots = snapshots or {}
        self.calls: list[tuple[str, str | None]] = []

    async def prices(self, symbol: str | None = None):
        self.calls.append(("prices", symbol))
        key = f"prices:{symbol}" if symbol else "prices"
        return self.snapshots.get(key) or self.snapshots["prices"]

    async def index(self):
        self.calls.append(("index", None))
        return self.snapshots["index"]

    async def digest(self):
        self.calls.append(("digest", None))
        return self.snapshots["digest"]


def test_looks_like_stock_keeps_real_asks_and_skips_analiz_yuko() -> None:
    assert looks_like_stock("яка ціна Netflix")
    assert looks_like_stock("Юко, яка ціна Netflix")
    assert looks_like_stock("скільки коштує акція Sony")
    assert looks_like_stock("який зараз індекс")
    assert looks_like_stock("дайджест акцій")
    assert looks_like_stock("stock digest")
    assert looks_like_stock("daily digest")
    assert looks_like_stock("щоденний дайджест")
    assert looks_like_stock("дайджест дня")
    assert looks_like_stock("покажи дайджест")
    assert looks_like_stock("покажіть дайджест")
    assert looks_like_stock("що в дайджесті дня")
    assert looks_like_stock("MVS-Index")
    assert looks_like_stock("NFLX")
    assert looks_like_stock("nflx")
    assert looks_like_stock("Nflx")
    assert looks_like_stock("скільки коштує NFLX")
    assert looks_like_stock("скільки коштує nflx")
    assert looks_like_stock("як там NFLX")
    assert looks_like_stock("як там nflx")
    assert looks_like_stock("NFLX сьогодні")
    assert looks_like_stock("nflx сьогодні")
    assert looks_like_stock("$NFLX")
    assert looks_like_stock("DIS")
    assert looks_like_stock("$DIS")
    assert looks_like_stock("(NFLX)")
    assert looks_like_stock("NFLX.")
    assert looks_like_stock("як там NFLX.")
    assert looks_like_stock("HOW IS NFLX")
    assert looks_like_stock("NFLX TODAY")
    assert looks_like_stock("яка ціна сьогодні")
    assert looks_like_stock("what about the price")
    assert looks_like_stock("6758.T")
    assert not looks_like_stock("Аналіз юко")
    assert not looks_like_stock("Аналіз Юко")
    assert not looks_like_stock("Юко, хто така Юйкун")
    assert not looks_like_stock("скільки коштує Elden Ring в Steam?")
    assert not looks_like_stock("яка реакція")
    assert not looks_like_stock("редакція")
    assert not looks_like_stock("фракція")
    assert not looks_like_stock("sticker")
    assert not looks_like_stock("stickers")
    assert not looks_like_stock("стікер")
    assert not looks_like_stock("[sticker]")
    assert not looks_like_stock("OK")
    assert not looks_like_stock("AI")
    assert not looks_like_stock("USA")
    assert not looks_like_stock("YUKO")
    assert not looks_like_stock("VII")
    assert not looks_like_stock("ціную тебе")
    assert not looks_like_stock("цінити аніме")
    assert not looks_like_stock("ціниш каву")
    assert not looks_like_stock("оцінити серію")
    assert not looks_like_stock("priceless")
    assert not looks_like_stock("індексація")
    assert not looks_like_stock("проіндексувати")
    assert not looks_like_stock("is Elden Ring in stock")
    assert not looks_like_stock("Stockholm")
    assert not looks_like_stock("livestock")
    assert not looks_like_stock("дайджест новин")
    assert not looks_like_stock("покажи дайджест новин")
    assert not looks_like_stock("покажи дайджест Steam")
    assert not looks_like_stock("daily digest news")
    assert not looks_like_stock("щоденний дайджест новин")
    assert not looks_like_stock("digestive")
    assert not looks_like_stock("digestion")
    assert not looks_like_stock("дайджест аніме")
    assert not looks_like_stock("I need to digest this")
    assert not looks_like_stock("дайджестом")
    assert not looks_like_stock("$DLC")
    assert not looks_like_stock("$OK")
    assert not looks_like_stock("$USD")
    assert not looks_like_stock("$lol")
    assert not looks_like_stock("dis")
    assert not looks_like_stock("Dis")
    assert not looks_like_stock("як там dis")
    assert not looks_like_stock("nflx.com")
    assert not looks_like_stock("NFLX.com")
    assert not looks_like_stock("https://nflx.com")
    assert not looks_like_stock("будь-якою ціною")
    assert not looks_like_stock("дорогою ціною")
    assert not looks_like_stock("ціною життя")
    assert not looks_like_stock("як там DLC")
    assert not looks_like_stock("як там FFXIV")
    assert not looks_like_stock("OST сьогодні")
    assert not looks_like_stock("DLC")
    assert not looks_like_stock("FFXIV")
    assert not looks_like_stock("OST")
    assert reply_may_fetch_stock("дайджест акцій")
    assert not reply_may_fetch_stock("Аналіз юко")


def test_resolve_stock_ask_prices_index_digest() -> None:
    assert resolve_stock_ask(query="NFLX") == ("prices", "NFLX")
    assert resolve_stock_ask(kind="prices", symbol="nflx") == ("prices", "NFLX")
    assert resolve_stock_ask(query="index") == ("index", None)
    assert resolve_stock_ask(query="індекс") == ("index", None)
    assert resolve_stock_ask(query="digest") == ("digest", None)
    assert resolve_stock_ask(query="дайджест") == ("digest", None)
    assert resolve_stock_ask() == ("prices", None)


def test_parse_mixed_prices_keeps_null_currency() -> None:
    snapshot = parse_stock_payload(_MIXED_PRICES, kind="prices")
    assert snapshot.status == "ok"
    assert snapshot.currency is None
    assert snapshot.stale is False
    assert snapshot.session_date == "2026-12-23"
    assert "Toei Animation" in snapshot.text.uk


def test_parse_stale_index_and_digest() -> None:
    index = parse_stock_payload(_INDEX, kind="index")
    digest = parse_stock_payload(_DIGEST, kind="digest")
    assert index.stale is True
    assert digest.stale is True
    assert digest.status == "ok"


def test_format_shows_stale_mixed_currency_and_demo() -> None:
    mixed = format_stock_context(parse_stock_payload(_MIXED_PRICES, kind="prices"), language="uk")
    stale = format_stock_context(parse_stock_payload(_INDEX, kind="index"), language="en")
    assert "currency: змішана (валюта конверта null)" in mixed
    assert "stale: false" in mixed
    assert "Демо, не сигнал купувати" in mixed
    assert "stale: true" in stale
    assert "This read is stale" in stale
    assert "Demo, not a buy signal" in stale
    assert "buy signal" in stale


@pytest.mark.asyncio
async def test_client_reads_public_get_routes() -> None:
    _ScriptedSession.calls = []
    _ScriptedSession.responses = {
        "symbol=NFLX": (200, _NFLX),
        "/api/v1/prices": (200, _MIXED_PRICES),
        "/api/v1/index": (200, _INDEX),
        "/api/v1/digest": (200, _DIGEST),
    }
    client = StockApiClient(base_url="http://api:8000")
    with patch("yuko.integrations.stock.aiohttp.ClientSession", _ScriptedSession):
        mixed = await client.prices()
        nflx = await client.prices("NFLX")
        index = await client.index()
        digest = await client.digest()
    assert mixed.currency is None
    assert nflx.symbol == "NFLX"
    assert nflx.currency == "USD"
    assert index.stale is True
    assert digest.stale is True
    joined = " ".join(_ScriptedSession.calls)
    assert "/api/v1/prices" in joined
    assert "symbol=NFLX" in joined
    assert "/api/v1/index" in joined
    assert "/api/v1/digest" in joined
    assert all(url.startswith("http://api:8000/api/v1/") for url in _ScriptedSession.calls)


@pytest.mark.asyncio
async def test_unknown_ticker_is_a_miss() -> None:
    _ScriptedSession.responses = {"symbol=NOPE": (404, {"detail": "Not found"})}
    client = StockApiClient(base_url="http://api:8000")
    with patch("yuko.integrations.stock.aiohttp.ClientSession", _ScriptedSession):
        snapshot = await client.prices("NOPE")
    assert snapshot.status == "missed"
    text = format_stock_context(snapshot, language="uk")
    assert "NOPE" in text
    assert "Не вигадуй ціну" in text


@pytest.mark.asyncio
async def test_silent_api_is_unavailable_without_hanging() -> None:
    client = StockApiClient(
        base_url="http://api:8000",
        timeout=aiohttp.ClientTimeout(total=0.2, connect=0.1, sock_read=0.1),
        max_attempts=2,
        retry_delay=0.05,
    )
    started = asyncio.get_running_loop().time()
    with patch("yuko.integrations.stock.aiohttp.ClientSession", _SlowSession):
        snapshot = await client.digest()
    elapsed = asyncio.get_running_loop().time() - started
    assert snapshot.status == "unavailable"
    assert elapsed < 2.0
    text = format_stock_context(snapshot, language="uk")
    assert "недоступні" in text
    assert "Не вигадуй ціни" in text


@pytest.mark.asyncio
async def test_tool_and_reply_agent_register_stock(settings) -> None:
    reader = FakeStockReader(
        {
            "prices": parse_stock_payload(_MIXED_PRICES, kind="prices"),
            "prices:NFLX": parse_stock_payload(_NFLX, kind="prices", symbol="NFLX"),
            "index": parse_stock_payload(_INDEX, kind="index"),
            "digest": parse_stock_payload(_DIGEST, kind="digest"),
        }
    )
    tool = StockTool(reader)
    text = await tool.as_text(kind="index", language="uk")
    assert "stale: true" in text
    assert "Демо, не сигнал купувати" in text
    agent = PydanticReplyAgent(ModelClient(settings))
    names = agent.registered_tool_names()
    assert "stock" in names
    deps = AgentDeps(chat_id=7, user_id=7, chat_type="private", language="uk", stock=tool)
    reply_text = await deps.stock.as_text(kind="prices", symbol="NFLX", language="en")  # type: ignore[union-attr]
    assert "Netflix (NFLX)" in reply_text
    assert "Demo, not a buy signal" in reply_text


@pytest.mark.asyncio
async def test_turn_prefetch_stock_and_silent_unavailable(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reader = FakeStockReader(
        {
            "prices:NFLX": parse_stock_payload(_NFLX, kind="prices", symbol="NFLX"),
            "index": parse_stock_payload(_INDEX, kind="index"),
            "digest": parse_stock_payload(_DIGEST, kind="digest"),
            "prices": parse_stock_payload(_MIXED_PRICES, kind="prices"),
        }
    )
    tool = StockTool(reader)
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="stock", query="NFLX"),
        reply=FakeReply(ReplyDraft(text="Netflix закрився.", language="uk")),
        stock_tool=tool,
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, яка ціна Netflix"))
    assert result.kind == "reply"
    assert reader.calls == [("prices", "NFLX")]
    assert "stale: false" in reply.last_user_text
    assert "Netflix (NFLX)" in reply.last_user_text
    assert "Демо, не сигнал купувати" in reply.last_user_text

    silent = FakeStockReader(
        {
            "prices": parse_stock_payload(None, kind="prices"),
            "index": parse_stock_payload(None, kind="index"),
            "digest": parse_stock_payload(None, kind="digest"),
        }
    )
    turns, reply, _intent, _vibe = await build_turns(
        sessions,
        intent=FakeIntent(intent="stock", query="digest"),
        reply=FakeReply(ReplyDraft(text="Дані недоступні.", language="uk")),
        stock_tool=StockTool(silent),
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="Юко, дайджест акцій"))
    assert result.kind == "reply"
    assert "недоступні" in reply.last_user_text


def test_compose_joins_mvs_shared_without_stock_database() -> None:
    compose = (_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    example = (_ROOT / ".env.example").read_text(encoding="utf-8")
    client = (_ROOT / "yuko" / "integrations" / "stock.py").read_text(encoding="utf-8")
    assert "mvs-shared" in compose
    assert "STOCK_API_URL" in compose
    assert "STOCK_API_URL" in example
    assert "session.post" not in client
    assert "DATABASE_URL" not in client
    assert "/api/v1/admin" not in client
    assert "mvs_index" not in client


def test_digest_unavailable_status_is_honest() -> None:
    payload = dict(_DIGEST)
    payload["status"] = "unavailable"
    snapshot = parse_stock_payload(payload, kind="digest")
    assert snapshot.status == "unavailable"
    text = format_stock_context(snapshot, language="en")
    assert "unavailable" in text
