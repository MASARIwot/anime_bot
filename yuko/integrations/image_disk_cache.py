"""Size-capped on-disk cache for remote catalog/poster image bytes.

Telegram prefers ``file_id`` reuse; this cache is the bot-side fallback when
URL send fails or we need to upload bytes ourselves. Injected at the
composition root — not a module-global store.
"""

from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path

import aiohttp

logger = logging.getLogger(__name__)

_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=8, connect=3, sock_read=6)
DEFAULT_MAX_BYTES = 64 * 1024 * 1024  # 64 MiB
DEFAULT_MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MiB per image (Telegram photo comfort)


class ImageDiskCache:
    """SHA-256 keyed file cache with LRU-ish eviction by mtime when over cap."""

    def __init__(
        self,
        root: Path,
        *,
        max_total_bytes: int = DEFAULT_MAX_BYTES,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        timeout: aiohttp.ClientTimeout | None = None,
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        if max_total_bytes < 1:
            raise ValueError("max_total_bytes must be positive")
        if max_file_bytes < 1:
            raise ValueError("max_file_bytes must be positive")
        self._root = root
        self._max_total = max_total_bytes
        self._max_file = max_file_bytes
        self._timeout = timeout or _REQUEST_TIMEOUT
        self._session = session
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self._root / digest

    def get(self, url: str) -> bytes | None:
        path = self.path_for(url)
        if not path.is_file():
            return None
        try:
            data = path.read_bytes()
        except OSError:
            logger.info("Image cache read failed for %s", path.name)
            return None
        if not data or len(data) > self._max_file:
            return None
        try:
            path.touch()
        except OSError:
            pass
        return data

    def put(self, url: str, data: bytes) -> Path | None:
        if not data or len(data) > self._max_file:
            return None
        path = self.path_for(url)
        try:
            path.write_bytes(data)
        except OSError:
            logger.info("Image cache write failed for %s", path.name)
            return None
        self._evict_if_needed()
        return path

    def total_bytes(self) -> int:
        total = 0
        for path in self._root.iterdir():
            if path.is_file():
                try:
                    total += path.stat().st_size
                except OSError:
                    continue
        return total

    def _evict_if_needed(self) -> None:
        entries: list[tuple[float, int, Path]] = []
        total = 0
        for path in self._root.iterdir():
            if not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            total += stat.st_size
            entries.append((stat.st_mtime, stat.st_size, path))
        if total <= self._max_total:
            return
        entries.sort(key=lambda item: item[0])  # oldest mtime first
        for _mtime, size, path in entries:
            if total <= self._max_total:
                break
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue
            total -= size

    async def fetch(self, url: str) -> bytes | None:
        """Return cached bytes or download once and store under the size cap."""
        cached = self.get(url)
        if cached is not None:
            return cached
        data = await self._download(url)
        if data is None:
            return None
        self.put(url, data)
        return data

    async def _download(self, url: str) -> bytes | None:
        if not url.startswith(("http://", "https://")):
            return None
        try:
            if self._session is not None:
                async with self._session.get(url, timeout=self._timeout) as response:
                    return await self._read_body(response)
            async with aiohttp.ClientSession(timeout=self._timeout) as session:
                async with session.get(url) as response:
                    return await self._read_body(response)
        except Exception:
            logger.info("Remote image download failed")
            return None

    async def _read_body(self, response: aiohttp.ClientResponse) -> bytes | None:
        if response.status != 200:
            return None
        content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type in {"text/html", "application/json", "text/plain", "text/xml"}:
            return None
        # Cap read so a huge response cannot fill memory before put() rejects.
        chunks: list[bytes] = []
        size = 0
        async for chunk in response.content.iter_chunked(64 * 1024):
            size += len(chunk)
            if size > self._max_file:
                return None
            chunks.append(chunk)
        return b"".join(chunks) if chunks else None


def cache_age_seconds(path: Path) -> float | None:
    """Test/helper: seconds since last mtime touch."""
    try:
        return max(0.0, time.time() - path.stat().st_mtime)
    except OSError:
        return None
