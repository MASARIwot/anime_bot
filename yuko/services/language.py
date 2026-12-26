"""Choose the UI language for a turn."""

from __future__ import annotations

import re

_UK_MARKERS = re.compile(r"[іїєґІЇЄҐ]")
_CYRILLIC = re.compile(r"[А-Яа-яЁёІіЇїЄєҐґ]")
_LATIN = re.compile(r"[A-Za-z]")
# Ingest prepends these Latin tokens; they are not the person's caption or text.
_INGEST_MEDIA_MARKER = re.compile(
    r"\[(?:photo|video|animation|sticker|document|audio|voice message)\]",
    re.IGNORECASE,
)
_INGEST_FORWARD_LABEL = re.compile(
    r"\[Forwarded(?: from [^\]]+)?\]",
    re.IGNORECASE,
)


def conversation_text(text: str) -> str:
    """The person's caption or message, without ingest media markers or a forward label."""
    sample = text or ""
    sample = _INGEST_FORWARD_LABEL.sub(" ", sample)
    sample = _INGEST_MEDIA_MARKER.sub(" ", sample)
    return " ".join(sample.split())


def _had_ingest_marker(text: str) -> bool:
    sample = text or ""
    return bool(_INGEST_MEDIA_MARKER.search(sample) or _INGEST_FORWARD_LABEL.search(sample))


def detect_language(text: str) -> str | None:
    """Return uk or en when the conversation text is clearly one language."""
    sample = conversation_text(text)
    cyr = len(_CYRILLIC.findall(sample))
    lat = len(_LATIN.findall(sample))
    if cyr >= 3 and cyr > lat:
        return "uk"
    if _UK_MARKERS.search(sample) and cyr >= lat:
        return "uk"
    if lat >= 3 and lat > cyr * 2:
        return "en"
    return None


def _is_slash_command(text: str) -> bool:
    """True for Telegram slash commands (Latin by convention, not conversation)."""
    return (text or "").lstrip().startswith("/")


def choose_language(
    text: str,
    *,
    preferred: str | None = None,
    language_code: str | None = None,
    chat_type: str | None = None,
) -> str:
    spoken = conversation_text(text)
    # Slash commands like /tasks are Latin tokens; do not let them override UI language.
    detected = None if _is_slash_command(spoken or text) else detect_language(spoken)
    if detected:
        return detected
    if preferred in {"uk", "en"}:
        return preferred
    # Slash commands are UA-first in groups and in the direct chat.
    # Telegram UI language_code=en is not a saved EN choice.
    if _is_slash_command(spoken or text):
        return "uk"
    # A captionless photo, sticker, or forward is unclear. App language is not a saved choice.
    if _had_ingest_marker(text) and not spoken:
        return "uk"
    code = (language_code or "").lower()
    if code.startswith("en"):
        return "en"
    if code.startswith("uk"):
        return "uk"
    return "uk"


def screen_callback_language(
    *,
    preferred: str | None = None,
    payload_language: str | None = None,
) -> str:
    """Language for taps on a personal screen such as memory or /settings.

    An explicit saved ``/language`` choice wins. Otherwise the screen keeps the
    language it was shown in. Telegram's UI ``language_code`` is ignored, and
    Ukrainian is the default when neither is set.
    """
    if preferred in {"uk", "en"}:
        return preferred
    if payload_language in {"uk", "en"}:
        return payload_language
    return "uk"


# Memory taps from #214 keep this name; settings taps use the same rule.
memory_callback_language = screen_callback_language


def reference_language(*, preferred: str | None = None, requested: str | None = None) -> str:
    """Language for published reference pages such as /capabilities.

    Ukrainian unless the person clearly chose English: ``/capabilities en`` or a
    saved ``/language en``. Telegram's UI ``language_code`` is not a clear choice
    here, since most Ukrainian members run an English client.
    """
    choice = (requested or "").strip().lower()
    if choice in {"uk", "en"}:
        return choice
    if preferred == "en":
        return "en"
    return "uk"
