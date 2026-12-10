from services.video import (
    MAX_VIDEO_DURATION_SECONDS,
    MAX_VIDEO_SIZE_BYTES,
    _within_limits,
)


def test_within_limits_accepts_small_short_clip():
    assert _within_limits(1_000_000, 10)


def test_within_limits_rejects_large_file():
    assert not _within_limits(MAX_VIDEO_SIZE_BYTES + 1, 10)


def test_within_limits_rejects_long_clip():
    assert not _within_limits(1_000_000, MAX_VIDEO_DURATION_SECONDS + 1)


def test_within_limits_allows_unknown_size_or_duration():
    assert _within_limits(None, None)
