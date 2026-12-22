"""Telegram 429 RetryAfter session middleware."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import SendMessage

from yuko.telegram.departure import DepartureMiddleware
from yuko.telegram.retry_after import RetryAfterMiddleware


def _retry_after(seconds: int = 1) -> TelegramRetryAfter:
    return TelegramRetryAfter(
        method=SendMessage(chat_id=1, text="x"),
        message="Too Many Requests: retry after 1",
        retry_after=seconds,
    )


@pytest.mark.asyncio
async def test_retry_after_sleeps_and_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def _sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("yuko.telegram.retry_after.asyncio.sleep", _sleep)

    calls = {"n": 0}

    async def make_request(bot, method):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _retry_after(2)
        return "ok"

    mw = RetryAfterMiddleware(max_retries=3, max_sleep_seconds=60)
    result = await mw(make_request, bot=SimpleNamespace(), method=SendMessage(chat_id=1, text="hi"))
    assert result == "ok"
    assert calls["n"] == 2
    assert sleeps == [2.0]


@pytest.mark.asyncio
async def test_retry_after_caps_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def _sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("yuko.telegram.retry_after.asyncio.sleep", _sleep)

    calls = {"n": 0}

    async def make_request(bot, method):
        calls["n"] += 1
        if calls["n"] == 1:
            raise _retry_after(120)
        return "ok"

    mw = RetryAfterMiddleware(max_retries=2, max_sleep_seconds=5)
    assert await mw(make_request, bot=SimpleNamespace(), method=SendMessage(chat_id=1, text="hi")) == "ok"
    assert sleeps == [5.0]


@pytest.mark.asyncio
async def test_retry_after_gives_up_after_max(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr("yuko.telegram.retry_after.asyncio.sleep", _sleep)

    async def make_request(bot, method):
        raise _retry_after(1)

    mw = RetryAfterMiddleware(max_retries=2)
    with pytest.raises(TelegramRetryAfter):
        await mw(make_request, bot=SimpleNamespace(), method=SendMessage(chat_id=1, text="hi"))


@pytest.mark.asyncio
async def test_departure_skips_retry_after() -> None:
    class _Ops:
        def __init__(self) -> None:
            self.calls = 0

        async def note_send_failure(self, chat_id: int, detail: str):
            self.calls += 1
            return None

    async def make_request(bot, method):
        raise _retry_after(1)

    ops = _Ops()
    mw = DepartureMiddleware(ops)  # type: ignore[arg-type]
    with pytest.raises(TelegramRetryAfter):
        await mw(make_request, bot=SimpleNamespace(), method=SendMessage(chat_id=-100, text="hi"))
    assert ops.calls == 0
