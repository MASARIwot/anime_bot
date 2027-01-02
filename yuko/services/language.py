"""Choose the UI language for a turn."""

from __future__ import annotations

import re
from collections.abc import Iterable

_UK_MARKERS = re.compile(r"[іїєґІЇЄҐ]")
_CYRILLIC = re.compile(r"[А-Яа-яЁёІіЇїЄєҐґ]")
_LATIN = re.compile(r"[A-Za-z]")
# Ingest prepends these Latin tokens; they are not the person's caption or text.
_INGEST_MEDIA_MARKER = re.compile(
    r"\[(?:photo|video|animation|sticker|document|audio|voice message)\]",
    re.IGNORECASE,
)
_INGEST_FORWARD_PREFIX = re.compile(r"^\[Forwarded(?: from |])", re.IGNORECASE)
_PRIMARY_TEAM_ONLY = re.compile(
    r"^\s*(?:@?(?:yuko|юко)\b[\s,]*)?(?:melvoice|melodic\s*voice|мелвойс|мелодік\s+войс)\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_PRIMARY_TEAM_ALIAS = re.compile(
    r"\b(?:melvoice|melodic\s*voice|мелвойс|мелодік\s+войс)\b",
    re.IGNORECASE,
)
_BOT_ADDRESS = re.compile(r"@?(?:yuko|юко)\b[\s,]*", re.IGNORECASE)
# English request or conversation words. Title particles such as "the" or "of" stay out.
_ENGLISH_CUE = re.compile(
    r"\b(?:what|who|whom|whose|how|why|where|when|which|"
    r"latest|newest|recent|releases?|dub|dubbed|subs?|subtitles?|"
    r"link|please|show|give|tell|find|search|hello|hi|hey|"
    r"thanks|thank|see|look|photo|picture)\b",
    re.IGNORECASE,
)
_TITLE_PARTICLE = frozenset(
    {"a", "an", "the", "of", "and", "or", "to", "in", "on", "for", "with", "no"}
)


def conversation_text(text: str) -> str:
    """The person's caption or message, without ingest media markers or a forward label."""
    sample = " ".join((text or "").split())
    if not sample:
        return ""
    sample = _strip_leading_forward_label(sample)
    marker = _INGEST_MEDIA_MARKER.match(sample)
    if marker and (marker.end() == len(sample) or sample[marker.end() :].startswith(" ")):
        # Ingest prepends the media marker; a caption may still mention the same token later.
        return sample[marker.end() :].strip()
    return sample


def _strip_leading_forward_label(sample: str) -> str:
    """Drop a leading ``[Forwarded…]`` wrapper. Names and titles may contain ``]``."""
    if not _INGEST_FORWARD_PREFIX.search(sample):
        return sample
    last_close = sample.rfind("]")
    if last_close == -1:
        return sample
    # Caption, if any, follows the wrapper's closing bracket. Names may contain ']'.
    return sample[last_close + 1 :].strip()


def _had_ingest_marker(text: str) -> bool:
    sample = " ".join((text or "").split())
    if _INGEST_FORWARD_PREFIX.search(sample):
        sample = _strip_leading_forward_label(sample)
        if not sample:
            return True
    marker = _INGEST_MEDIA_MARKER.match(sample)
    return bool(marker and (marker.end() == len(sample) or sample[marker.end() :].startswith(" ")))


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


def _without_team_name(text: str) -> str:
    """Drop the primary team alias so Latin letters in that name do not decide language."""
    sample = _PRIMARY_TEAM_ALIAS.sub(" ", text or "")
    return " ".join(sample.split())


def _without_names(text: str) -> str:
    sample = _without_team_name(text)
    sample = _BOT_ADDRESS.sub(" ", sample)
    return " ".join(sample.split()).strip(" .!?")


def _looks_like_latin_title(remaining: str) -> bool:
    """True for a bare Latin title, not a sentence-case English phrase."""
    words = remaining.split()
    latin = len(_LATIN.findall(remaining))
    if latin < 4 or not (1 <= len(words) <= 8):
        return False
    if len(words) == 1:
        return True
    for word in words:
        letters = "".join(ch for ch in word if ch.isalpha())
        if not letters:
            continue
        if letters.casefold() in _TITLE_PARTICLE:
            continue
        if not (letters[:1].isupper() or letters.isupper()):
            return False
    return True


def is_language_neutral_name(text: str) -> bool:
    """True when the message is only a Latin team or title name."""
    spoken = conversation_text(text)
    if not spoken or _is_slash_command(spoken):
        return False
    if _PRIMARY_TEAM_ONLY.match(spoken):
        return True
    remaining = _without_names(spoken)
    if not remaining:
        return bool(_PRIMARY_TEAM_ALIAS.search(spoken))
    if _CYRILLIC.search(remaining) or "?" in remaining or _ENGLISH_CUE.search(remaining):
        return False
    # Short tokens such as "ok" still follow the usual unclear-message rule.
    return _looks_like_latin_title(remaining)


def conversation_language(texts: Iterable[str]) -> str | None:
    """Newest clearly spoken language in recent chat lines, skipping bare names."""
    for text in texts:
        spoken = conversation_text(text)
        if not spoken or is_language_neutral_name(spoken):
            continue
        found = detect_language(_without_team_name(spoken) or spoken)
        if found:
            return found
    return None


def choose_language(
    text: str,
    *,
    preferred: str | None = None,
    language_code: str | None = None,
    chat_type: str | None = None,
    unclear: bool = False,
    conversation: str | None = None,
) -> str:
    spoken = conversation_text(text)
    name_neutral = is_language_neutral_name(spoken or text)
    # Slash commands like /tasks are Latin tokens; do not let them override UI language.
    # A Latin team or title name is not a language choice either.
    if _is_slash_command(spoken or text) or name_neutral:
        detected = None
    else:
        detected = detect_language(_without_team_name(spoken) or spoken)
    if detected:
        return detected
    if preferred in {"uk", "en"}:
        return preferred
    # Slash commands are UA-first in groups and in the direct chat.
    # Telegram UI language_code=en is not a saved EN choice.
    if _is_slash_command(spoken or text):
        return "uk"
    # A captionless photo, sticker, or forward is unclear. App language is not a saved choice.
    if unclear or (_had_ingest_marker(text) and not spoken):
        return "uk"
    if name_neutral:
        if conversation in {"uk", "en"}:
            return conversation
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
