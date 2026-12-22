"""Size-capped disk cache for remote catalog/poster bytes."""

from __future__ import annotations

from pathlib import Path

import pytest

from yuko.integrations.image_disk_cache import ImageDiskCache


def test_put_get_and_path(tmp_path: Path) -> None:
    cache = ImageDiskCache(tmp_path, max_total_bytes=1024, max_file_bytes=512)
    url = "https://example.test/a.png"
    assert cache.get(url) is None
    written = cache.put(url, b"abc")
    assert written is not None
    assert cache.get(url) == b"abc"
    assert written == cache.path_for(url)


def test_rejects_oversize_file(tmp_path: Path) -> None:
    cache = ImageDiskCache(tmp_path, max_total_bytes=10_000, max_file_bytes=4)
    assert cache.put("https://example.test/big.png", b"12345") is None
    assert cache.get("https://example.test/big.png") is None


def test_evicts_oldest_when_over_cap(tmp_path: Path) -> None:
    cache = ImageDiskCache(tmp_path, max_total_bytes=9, max_file_bytes=8)
    first = cache.put("https://example.test/1.png", b"12345")
    assert first is not None
    # Make first look older than the next write.
    import os

    older = first.stat().st_mtime - 10
    os.utime(first, (older, older))
    second = cache.put("https://example.test/2.png", b"67890")
    assert second is not None
    assert not first.exists()
    assert cache.get("https://example.test/2.png") == b"67890"
    assert cache.total_bytes() <= 9


@pytest.mark.asyncio
async def test_fetch_uses_injected_session(tmp_path: Path) -> None:
    class _Resp:
        status = 200
        headers = {"Content-Type": "image/png"}

        def __init__(self, body: bytes) -> None:
            self._body = body

        @property
        def content(self):
            class _Stream:
                def __init__(self, body: bytes) -> None:
                    self._body = body
                    self._done = False

                async def iter_chunked(self, _size: int):
                    if not self._done:
                        self._done = True
                        yield self._body

            return _Stream(self._body)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    class _Session:
        def __init__(self) -> None:
            self.urls: list[str] = []

        def get(self, url, timeout=None):
            self.urls.append(url)
            return _Resp(b"img-bytes")

    session = _Session()
    cache = ImageDiskCache(tmp_path, session=session)  # type: ignore[arg-type]
    data = await cache.fetch("https://cdn.example/char.png")
    assert data == b"img-bytes"
    assert session.urls == ["https://cdn.example/char.png"]
    # Second fetch is disk-only.
    session.urls.clear()
    assert await cache.fetch("https://cdn.example/char.png") == b"img-bytes"
    assert session.urls == []
