"""Instrumentation helpers. Depend only on SampleSink — never on Postgres."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from typing import AsyncIterator, TypeVar

from yuko.services.metrics.recorder import SampleSink

T = TypeVar("T")


@asynccontextmanager
async def span(recorder: SampleSink | None, name: str) -> AsyncIterator[None]:
    start = time.perf_counter()
    ok = True
    try:
        yield
    except BaseException:
        ok = False
        raise
    finally:
        if recorder is not None:
            recorder.record(name, (time.perf_counter() - start) * 1000.0, ok=ok)


async def timed(
    recorder: SampleSink | None,
    name: str,
    awaitable: Awaitable[T],
) -> T:
    async with span(recorder, name):
        return await awaitable


def wrap_async(
    recorder: SampleSink | None,
    name: str,
    fn: Callable[..., Awaitable[T]],
) -> Callable[..., Awaitable[T]]:
    async def _wrapped(*args, **kwargs) -> T:
        return await timed(recorder, name, fn(*args, **kwargs))

    return _wrapped
