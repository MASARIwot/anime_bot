"""Outbound HTTP metrics: classify APIs, record on the shared session, /stats."""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from aiohttp import web

from yuko.domain.metrics import MetricName
from yuko.integrations.http_metrics import classify_outbound_call
from yuko.integrations.http_session import close_outbound_session, create_outbound_session
from yuko.integrations.telegraph import TelegraphClient
from yuko.repositories.metrics import PostgresMetricsRepository
from yuko.services.metrics import MetricsRecorder, StatsService
from yuko.settings import ConfigLoader


class _Sink:
    def __init__(self) -> None:
        self.samples: list[tuple[str, float, bool]] = []

    def record(self, name: str, duration_ms: float, *, ok: bool = True) -> None:
        self.samples.append((name, duration_ms, ok))


@pytest.mark.parametrize(
    ("url", "content_type", "expected"),
    [
        ("https://api.jikan.moe/v4/anime?q=totoro", "application/json", MetricName.API_JIKAN),
        ("https://graphql.anilist.co", "application/json", MetricName.API_ANILIST),
        ("https://api.mikai.me/public/v1/anime?search=Frieren", "application/json", MetricName.API_MIKAI),
        (
            "https://store.steampowered.com/api/storesearch/?term=hades",
            "application/json",
            MetricName.API_STEAM,
        ),
        (
            "https://store.steampowered.com/feeds/news/app/1145360/?l=ukrainian",
            "application/rss+xml",
            MetricName.API_STEAM_NEWS,
        ),
        ("https://api.duckduckgo.com/?q=yuko", "application/json", MetricName.API_DDG),
        ("https://html.duckduckgo.com/html/", "text/html", MetricName.API_DDG),
        (
            "https://40k.gallery/wp-json/wp/v2/media?search=Guilliman",
            "application/json",
            MetricName.API_GALLERY40K,
        ),
        (
            "https://warhammer40k.fandom.com/api.php?action=query",
            "application/json",
            MetricName.API_FANDOM,
        ),
        ("https://api.telegra.ph/createPage", "application/json", MetricName.API_TELEGRAPH),
        ("https://gi.yatta.moe/api/v2/en/avatar", "application/json", MetricName.API_GENSHIN),
        ("https://sr.yatta.moe/api/v2/en/avatar", "application/json", MetricName.API_STARRAIL),
        (
            "https://wahapedia.ru/wh40k11ed/Datasheets.csv",
            "text/csv",
            MetricName.API_WARHAMMER,
        ),
        (
            "https://cdn.myanimelist.net/images/anime/1.jpg",
            "image/jpeg",
            MetricName.API_IMAGE,
        ),
        (
            "https://artwork.40k.gallery/guilliman.jpg",
            None,
            MetricName.API_IMAGE,
        ),
        (
            "https://gi.yatta.moe/assets/UI/avatar/10000002.png",
            "image/png",
            MetricName.API_IMAGE,
        ),
        (
            "https://s4.anilist.co/file/anilistcdn/media/anime/cover.jpg",
            None,
            MetricName.API_IMAGE,
        ),
        (
            "http://api:8000/api/v1/prices?symbol=NFLX",
            "application/json",
            MetricName.API_STOCK,
        ),
        ("http://api:8000/api/v1/index", "application/json", MetricName.API_STOCK),
        ("http://api:8000/api/v1/digest", "application/json", MetricName.API_STOCK),
        ("https://example.test/unknown", "application/json", MetricName.API_OTHER),
    ],
)
def test_classify_outbound_call(url: str, content_type: str | None, expected: str) -> None:
    assert classify_outbound_call(url, content_type=content_type) == expected


@asynccontextmanager
async def _local_server():
    async def ok(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def fail(_request: web.Request) -> web.Response:
        return web.Response(status=503, text="nope")

    async def slow_image(_request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(status=200, headers={"Content-Type": "image/jpeg"})
        await response.prepare(_request)
        await asyncio.sleep(0.05)
        await response.write(b"\xff\xd8fakejpeg")
        await response.write_eof()
        return response

    async def head_ok(_request: web.Request) -> web.Response:
        return web.Response(status=200, headers={"Content-Type": "image/png"})

    app = web.Application()
    app.router.add_get("/ok", ok)
    app.router.add_get("/fail", fail)
    app.router.add_get("/poster.jpg", slow_image)
    app.router.add_head("/icon.png", head_ok)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    sockets = site._server.sockets  # type: ignore[union-attr]
    port = sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_shared_session_records_success_error_and_image_body() -> None:
    sink = _Sink()
    session = create_outbound_session(metrics=sink)
    try:
        async with _local_server() as base:
            async with session.get(f"{base}/ok") as response:
                assert response.status == 200
                await response.json()
            async with session.get(f"{base}/fail") as response:
                assert response.status == 503
                await response.read()
            started = time.perf_counter()
            async with session.get(f"{base}/poster.jpg") as response:
                body = await response.read()
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            assert body.startswith(b"\xff\xd8")
            async with session.head(f"{base}/icon.png") as response:
                assert response.status == 200
    finally:
        await close_outbound_session(session)

    names = [row[0] for row in sink.samples]
    assert names == [
        MetricName.API_OTHER,
        MetricName.API_OTHER,
        MetricName.API_IMAGE,
        MetricName.API_IMAGE,
    ]
    assert sink.samples[0][2] is True
    assert sink.samples[1][2] is False
    assert sink.samples[2][2] is True
    # Body sleep is ~50ms; TTFB-only timing would miss it.
    assert sink.samples[2][1] >= 40.0
    assert sink.samples[2][1] <= elapsed_ms + 20.0


@pytest.mark.asyncio
async def test_shared_session_records_transport_error() -> None:
    sink = _Sink()
    session = create_outbound_session(metrics=sink)
    try:
        with pytest.raises(aiohttp.ClientConnectorError):
            async with session.get("http://127.0.0.1:1/") as response:
                await response.read()
    finally:
        await close_outbound_session(session)

    assert len(sink.samples) == 1
    name, duration_ms, ok = sink.samples[0]
    assert name == MetricName.API_OTHER
    assert ok is False
    assert duration_ms >= 0.0


@pytest.mark.asyncio
async def test_http_record_does_not_wait_on_metrics_flush(sessions) -> None:
    repo = PostgresMetricsRepository(sessions)

    class SlowRepo:
        def __init__(self) -> None:
            self.gate = asyncio.Event()

        async def insert_samples(self, samples):
            await self.gate.wait()
            return await repo.insert_samples(samples)

    slow = SlowRepo()
    recorder = MetricsRecorder(slow, max_queue=8, batch_size=2, flush_interval=0.05)  # type: ignore[arg-type]
    recorder.start()
    session = create_outbound_session(metrics=recorder)
    try:
        async with _local_server() as base:
            started = time.perf_counter()
            async with session.get(f"{base}/ok") as response:
                await response.json()
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            assert elapsed_ms < 500.0
            assert recorder.flushed == 0
            slow.gate.set()
            for _ in range(50):
                if recorder.flushed >= 1:
                    break
                await asyncio.sleep(0.05)
            assert recorder.flushed >= 1
    finally:
        slow.gate.set()
        await close_outbound_session(session)
        await recorder.stop()


@pytest.mark.asyncio
async def test_session_without_metrics_still_serves() -> None:
    session = create_outbound_session()
    try:
        async with _local_server() as base:
            async with session.get(f"{base}/ok") as response:
                assert await response.json() == {"ok": True}
    finally:
        await close_outbound_session(session)


@pytest.mark.asyncio
async def test_telegraph_reuses_shared_session() -> None:
    shared = MagicMock()
    response = MagicMock()
    response.status = 200
    response.json = AsyncMock(
        return_value={
            "ok": True,
            "result": {
                "path": "Doc-1",
                "url": "https://telegra.ph/Doc-1",
                "title": "Doc",
            },
        }
    )

    @asynccontextmanager
    async def _post(*args, **kwargs):
        yield response

    shared.post = _post
    client = TelegraphClient(api_base="https://api.telegra.ph", session=shared)
    with patch("aiohttp.ClientSession") as ctor:
        page = await client.create_page(
            access_token="tok",
            title="Doc",
            content=["hello"],
        )
        ctor.assert_not_called()
    assert page.path == "Doc-1"


@pytest.mark.asyncio
async def test_stats_renders_outbound_http_group(
    sessions, settings: ConfigLoader
) -> None:
    from datetime import datetime, timezone

    repo = PostgresMetricsRepository(sessions)
    stats = StatsService(repo, settings)
    now = datetime.now(timezone.utc)
    await repo.insert_minute_at(
        name=MetricName.API_JIKAN,
        bucket=now.replace(second=0, microsecond=0),
        count=4,
        errors=1,
        sum_ms=800.0,
        min_ms=80.0,
        max_ms=400.0,
        p50_ms=150.0,
        p95_ms=380.0,
    )
    await repo.insert_minute_at(
        name=MetricName.API_IMAGE,
        bucket=now.replace(second=0, microsecond=0),
        count=2,
        errors=0,
        sum_ms=240.0,
        min_ms=90.0,
        max_ms=150.0,
        p50_ms=120.0,
        p95_ms=148.0,
    )
    text = await stats.render(hours=6)
    assert "Вихідний HTTP" in text
    assert "jikan" in text
    assert "🔴" in text
    assert "фото" in text
    assert "<pre>" in text
    assert "p50" in text
    assert "p95" in text
