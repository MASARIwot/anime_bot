"""Video understanding: download a Telegram video/animation and extract a
handful of evenly spaced JPEG keyframes for the vision model to look at."""

import asyncio
import logging
import tempfile
from pathlib import Path

import aiohttp
from aiogram import Bot

from config import current_config

logger = logging.getLogger(__name__)

MAX_VIDEO_SIZE_BYTES = 15 * 1024 * 1024  # 15MB — bounds download + ffmpeg cost
MAX_VIDEO_DURATION_SECONDS = 45  # bounds vision-token cost (fewer/less varied frames beyond this)
KEYFRAME_COUNT = 4
FALLBACK_DURATION_SECONDS = 10  # used when Telegram doesn't report a duration


def _within_limits(file_size: int | None, duration: int | None) -> bool:
    if file_size and file_size > MAX_VIDEO_SIZE_BYTES:
        return False
    if duration and duration > MAX_VIDEO_DURATION_SECONDS:
        return False
    return True


async def _download(bot: Bot, file_id: str) -> bytes | None:
    telegram_file = await bot.get_file(file_id)
    if not telegram_file.file_path:
        return None
    file_url = f"https://api.telegram.org/file/bot{current_config().bot_token}/{telegram_file.file_path}"
    async with aiohttp.ClientSession() as session:
        async with session.get(file_url) as response:
            response.raise_for_status()
            return await response.read()


async def _extract_frame_at(video_path: Path, timestamp: float, output_path: Path) -> bool:
    proc = await asyncio.create_subprocess_exec(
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
    await proc.wait()
    return output_path.exists()


async def extract_keyframes(
    bot: Bot, file_id: str, file_size: int | None, duration: int | None
) -> list[bytes] | None:
    """Download a Telegram video/animation and extract evenly spaced JPEG
    keyframes. Returns None if the clip exceeds guard rails, has no frames,
    or ffmpeg/download fails."""
    if not _within_limits(file_size, duration):
        logger.info(
            "[video] skipped: size=%s duration=%s exceeds limits", file_size, duration
        )
        return None

    try:
        video_bytes = await _download(bot, file_id)
    except Exception as e:
        logger.warning("[video] download error: %s", e)
        return None

    if not video_bytes:
        return None

    effective_duration = duration or FALLBACK_DURATION_SECONDS
    timestamps = [
        effective_duration * (i + 1) / (KEYFRAME_COUNT + 1) for i in range(KEYFRAME_COUNT)
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        video_path = tmp_path / "clip.mp4"
        video_path.write_bytes(video_bytes)

        frames: list[bytes] = []
        for i, ts in enumerate(timestamps):
            frame_path = tmp_path / f"frame_{i}.jpg"
            try:
                if await _extract_frame_at(video_path, ts, frame_path):
                    frames.append(frame_path.read_bytes())
            except Exception as e:
                logger.warning("[video] ffmpeg error at %.1fs: %s", ts, e)

        return frames or None
