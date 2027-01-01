"""Outbound HTTP metrics: one hook on the shared aiohttp session.

``record`` is fire-and-forget (``SampleSink`` / ``MetricsRecorder``). The
request path never awaits Postgres. Classification is URL + content-type so
Support ``/stats`` can show AniList, Steam, image fetches, leftover Jikan, and the rest
as separate rows.

aiohttp discourages subclassing ``ClientSession``, and ``get`` / ``post`` /
``head`` call ``_request`` directly. This module wraps the shared session and
meters those verbs so duration includes body read.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Protocol
from urllib.parse import urlparse

import aiohttp

from yuko.domain.metrics import MetricName

logger = logging.getLogger(__name__)

_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif")
_IMAGE_HOST_SUFFIXES = (
    "steamstatic.com",
    "myanimelist.net",
    "wikia.nocookie.net",
    "artwork.40k.gallery",
)


class OutboundSampleSink(Protocol):
    """Hot-path recorder. ``record`` must never await I/O."""

    def record(self, name: str, duration_ms: float, *, ok: bool = True) -> None: ...


def classify_outbound_call(url: str, *, content_type: str | None = None) -> str:
    """Map an outbound URL (and optional response type) to a stable metric name."""
    parsed = urlparse(str(url))
    host = (parsed.hostname or "").lower().rstrip(".")
    path = parsed.path or ""
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype.startswith("image/") or _looks_like_image(host, path):
        return MetricName.API_IMAGE
    if host == "api.jikan.moe" or host.endswith(".jikan.moe"):
        return MetricName.API_JIKAN
    if host == "graphql.anilist.co":
        return MetricName.API_ANILIST
    if host == "api.mikai.me":
        return MetricName.API_MIKAI
    if host == "store.steampowered.com" or host.endswith(".steampowered.com"):
        if "/feeds/news/" in path:
            return MetricName.API_STEAM_NEWS
        return MetricName.API_STEAM
    if host == "duckduckgo.com" or host.endswith(".duckduckgo.com"):
        return MetricName.API_DDG
    if host == "40k.gallery" or host.endswith(".40k.gallery"):
        return MetricName.API_GALLERY40K
    if host.endswith(".fandom.com") or host == "fandom.com":
        return MetricName.API_FANDOM
    if host == "api.telegra.ph" or host.endswith(".telegra.ph") or host == "telegra.ph":
        return MetricName.API_TELEGRAPH
    if host == "gi.yatta.moe":
        return MetricName.API_GENSHIN
    if host == "sr.yatta.moe":
        return MetricName.API_STARRAIL
    if host == "wahapedia.ru" or host.endswith(".wahapedia.ru"):
        return MetricName.API_WARHAMMER
    if path.startswith("/api/v1/prices") or path.startswith("/api/v1/index") or path.startswith(
        "/api/v1/digest"
    ):
        return MetricName.API_STOCK
    return MetricName.API_OTHER


def _looks_like_image(host: str, path: str) -> bool:
    lower_path = path.lower()
    if lower_path.endswith(_IMAGE_SUFFIXES):
        return True
    if any(host == suffix or host.endswith("." + suffix) for suffix in _IMAGE_HOST_SUFFIXES):
        return True
    if host.endswith(".anilist.co") and host != "graphql.anilist.co":
        return True
    if host in {"gi.yatta.moe", "sr.yatta.moe"} and "/assets/" in lower_path:
        return True
    return False


def _emit(
    sink: OutboundSampleSink,
    url: str,
    duration_ms: float,
    *,
    ok: bool,
    content_type: str | None,
) -> None:
    try:
        sink.record(
            classify_outbound_call(url, content_type=content_type),
            duration_ms,
            ok=ok,
        )
    except Exception:
        logger.debug("Outbound HTTP metric dropped", exc_info=True)


def _response_content_type(response: Any) -> str | None:
    ctype = getattr(response, "content_type", None)
    if ctype:
        return str(ctype)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("Content-Type") if hasattr(headers, "get") else None
    return str(raw) if raw else None


class _MeteredRequest:
    """Wrap aiohttp's request context so duration includes body read."""

    __slots__ = (
        "_inner",
        "_sink",
        "_url",
        "_start",
        "_status",
        "_content_type",
        "_recorded",
    )

    def __init__(self, inner: Any, sink: OutboundSampleSink, url: str) -> None:
        self._inner = inner
        self._sink = sink
        self._url = url
        self._start = 0.0
        self._status: int | None = None
        self._content_type: str | None = None
        self._recorded = False

    def _capture(self, response: Any) -> None:
        status = getattr(response, "status", None)
        self._status = int(status) if status is not None else None
        self._content_type = _response_content_type(response)

    def _finish(self, *, failed: bool) -> None:
        if self._recorded:
            return
        self._recorded = True
        duration_ms = (time.perf_counter() - self._start) * 1000.0
        status_ok = self._status is None or self._status < 400
        _emit(
            self._sink,
            self._url,
            duration_ms,
            ok=(not failed) and status_ok,
            content_type=self._content_type,
        )

    def __await__(self):
        return self._await_response().__await__()

    async def _await_response(self) -> Any:
        self._start = time.perf_counter()
        try:
            response = await self._inner
        except BaseException:
            self._finish(failed=True)
            raise
        self._capture(response)
        # Bare ``await session.get()`` never reads the body through us; record
        # time-to-headers so the sample is not lost. Call sites use ``async with``.
        self._finish(failed=False)
        return response

    async def __aenter__(self) -> Any:
        self._start = time.perf_counter()
        try:
            response = await self._inner.__aenter__()
        except BaseException:
            self._finish(failed=True)
            raise
        self._capture(response)
        return response

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
        try:
            return await self._inner.__aexit__(exc_type, exc, tb)
        finally:
            self._finish(failed=exc_type is not None)


class OutboundHttpSession:
    """Shared-session facade: keep-alive aiohttp plus fire-and-forget metrics."""

    def __init__(
        self,
        inner: aiohttp.ClientSession,
        metrics: OutboundSampleSink | None = None,
    ) -> None:
        self._inner = inner
        self._metrics = metrics

    @property
    def closed(self) -> bool:
        return self._inner.closed

    @property
    def connector(self) -> aiohttp.BaseConnector | None:
        return self._inner.connector

    async def close(self) -> None:
        await self._inner.close()

    def _meter(self, inner: Any, url: Any) -> Any:
        sink = self._metrics
        if sink is None:
            return inner
        return _MeteredRequest(inner, sink, str(url))

    def request(self, method: str, url: Any, **kwargs: Any) -> Any:
        return self._meter(self._inner.request(method, url, **kwargs), url)

    def get(self, url: Any, **kwargs: Any) -> Any:
        return self._meter(self._inner.get(url, **kwargs), url)

    def post(self, url: Any, **kwargs: Any) -> Any:
        return self._meter(self._inner.post(url, **kwargs), url)

    def head(self, url: Any, **kwargs: Any) -> Any:
        return self._meter(self._inner.head(url, **kwargs), url)
