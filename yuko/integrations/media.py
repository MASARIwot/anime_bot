"""Download Telegram files and extract video keyframes. No environment reads."""

from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

MAX_VIDEO_SIZE_BYTES = 15 * 1024 * 1024
MAX_VIDEO_DURATION_SECONDS = 45
MAX_IMAGE_SIZE_BYTES = 15 * 1024 * 1024
KEYFRAME_COUNT = 4
FALLBACK_DURATION_SECONDS = 10


class FileDownloader(Protocol):
    async def download(self, file_id: str) -> Any: ...


def within_video_limits(file_size: int | None, duration: int | None) -> bool:
    if file_size and file_size > MAX_VIDEO_SIZE_BYTES:
        return False
    if duration and duration > MAX_VIDEO_DURATION_SECONDS:
        return False
    return True


def within_image_limits(file_size: int | None) -> bool:
    if file_size and file_size > MAX_IMAGE_SIZE_BYTES:
        return False
    return True


def keyframe_timestamps(duration: int | None) -> list[float]:
    effective = duration or FALLBACK_DURATION_SECONDS
    return [effective * (index + 1) / (KEYFRAME_COUNT + 1) for index in range(KEYFRAME_COUNT)]


def mime_for_name(name: str | None, fallback: str = "image/jpeg") -> str:
    lower = (name or "").lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".gif"):
        return "image/gif"
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    return fallback


async def download_telegram_file(bot: FileDownloader, file_id: str) -> bytes | None:
    """Download through the bot client so the token never appears in a URL we build."""
    try:
        downloaded = await bot.download(file_id)
    except Exception as exc:
        logger.warning("Telegram download failed: %s", type(exc).__name__)
        return None
    if downloaded is None:
        return None
    if isinstance(downloaded, (bytes, bytearray)):
        return bytes(downloaded)
    read = getattr(downloaded, "read", None)
    if read is None:
        return None
    data = read()
    if asyncio.iscoroutine(data):
        data = await data
    if not data:
        return None
    return bytes(data)


async def _extract_frame_at(video_path: Path, timestamp: float, output_path: Path) -> bool:
    process = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-y",
        "-ss",
        str(max(0.0, timestamp)),
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(output_path),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await process.wait()
    return output_path.exists() and output_path.stat().st_size > 0


async def extract_keyframes_from_bytes(video_bytes: bytes, duration: int | None) -> list[bytes] | None:
    if not video_bytes:
        return None
    timestamps = keyframe_timestamps(duration)
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            video_path = root / "clip.mp4"
            video_path.write_bytes(video_bytes)
            frames: list[bytes] = []
            for index, timestamp in enumerate(timestamps):
                frame_path = root / f"frame_{index}.jpg"
                try:
                    if await _extract_frame_at(video_path, timestamp, frame_path):
                        frames.append(frame_path.read_bytes())
                except Exception as exc:
                    logger.warning("Keyframe extraction failed: %s", type(exc).__name__)
            return frames or None
    except Exception as exc:
        logger.warning("Keyframe extraction failed: %s", type(exc).__name__)
        return None


async def extract_keyframes(
    bot: FileDownloader,
    file_id: str,
    file_size: int | None,
    duration: int | None,
) -> list[bytes] | None:
    if not within_video_limits(file_size, duration):
        logger.info("Video skipped because it exceeds size or duration limits")
        return None
    video_bytes = await download_telegram_file(bot, file_id)
    if not video_bytes:
        return None
    if len(video_bytes) > MAX_VIDEO_SIZE_BYTES:
        logger.info("Video skipped because the downloaded size exceeds the limit")
        return None
    return await extract_keyframes_from_bytes(video_bytes, duration)
