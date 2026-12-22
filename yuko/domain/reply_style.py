"""Trailing emoji policy for café replies.

The reply model chooses its own wording, including any trailing smiley.
Nothing in the send path appends emoji. A group reply may omit a closer
emoji, or use a different one than the previous turn. Repeating the same
trailing emoji is dropped rather than replaced with another smiley.
"""

from __future__ import annotations

_JOINERS = frozenset({"\u200d", "\ufe0e", "\ufe0f", "\u20e3"})
_SKIN_TONES = range(0x1F3FB, 0x1F400)


def _is_emoji_unit(ch: str) -> bool:
    if not ch:
        return False
    if ch in _JOINERS:
        return True
    code = ord(ch)
    if code in _SKIN_TONES:
        return True
    if 0x1F1E6 <= code <= 0x1F1FF:
        return True
    if 0x1F300 <= code <= 0x1FAFF:
        return True
    if 0x2600 <= code <= 0x27BF:
        return True
    if 0x2300 <= code <= 0x23FF:
        return True
    return False


def trailing_emoji(text: str) -> str | None:
    """Return the trailing emoji cluster, or None when the reply has none."""
    raw = (text or "").rstrip()
    if not raw:
        return None
    index = len(raw)
    while index > 0 and _is_emoji_unit(raw[index - 1]):
        index -= 1
    cluster = raw[index:]
    if not cluster or not any(ch not in _JOINERS for ch in cluster):
        return None
    return cluster


def omit_repeated_trailing_emoji(text: str, previous: str | None) -> str:
    """Drop a trailing emoji when it repeats the previous reply's closer.

    The line stays valid with no replacement smiley. A different closer, or
    no closer at all, is left unchanged.
    """
    current = trailing_emoji(text)
    prior = trailing_emoji(previous or "")
    if not current or not prior or current != prior:
        return text
    body = (text or "").rstrip()
    if not body.endswith(current):
        return text
    trimmed = body[: -len(current)].rstrip()
    return trimmed or text
