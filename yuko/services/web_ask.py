"""Detect a direct web-search ask and recover the topic to look up.

A bare «Погугли» / “google it” has no query of its own. The topic then
comes from the classifier or from recent user lines in the same chat.
"""

from __future__ import annotations

import re

from yuko.integrations.web_search import normalize_query
from yuko.services.entity_lookup import looks_like_entity_ask

# Imperative / “go search” phrasing. Word tokens, so “research” is not “search”.
_SEARCH_ASK_RE = re.compile(
    r"(?:"
    r"\bпогугл\w*|\bзагугл\w*|\bгугл\w*|"
    r"\bпошукай\b|\bпошукайте\b|"
    r"\bgoogle\b|\bsearch\b|"
    r"\blook\s+up\b|"
    r"\bзнайди\b|\bзнайдіть\b"
    r")",
    re.IGNORECASE,
)

# Current-events phrasing that should hit live search even without «погугли».
_CURRENT_INFO_RE = re.compile(
    r"(?:"
    r"останн\w*\s+відкритт|"
    r"нов\w*\s+відкритт|"
    r"recent\s+discover|"
    r"latest\s+discover|"
    r"що\s+нового\s+дізнал|"
    r"steam\s*awards|стім\s*awards|стим\s*awards|"
    r"нагороди?\s+(?:steam|стім|стим)|"
    r"(?:steam|стім|стим)\s+нагород|"
    r"голосуван\w*.{0,24}(?:steam|стім|стим|awards)|"
    r"(?:steam|стім|стим|awards).{0,24}голосуван"
    r")",
    re.IGNORECASE,
)

_QUESTIONISH_RE = re.compile(r"[?？]|^(?:чи|що|як|де|коли|хто|why|what|who|where|when|is|are)\b", re.IGNORECASE)

_MAX_QUERY_CHARS = 200


def looks_like_search_ask(text: str) -> bool:
    """True when the user is asking Yuko to search / google something."""
    return bool(_SEARCH_ASK_RE.search(text or ""))


def looks_like_current_info_ask(text: str) -> bool:
    """True when the user is asking for recent discoveries or similar live news."""
    return bool(_CURRENT_INFO_RE.search(text or ""))


# «Ну перевіряй» / “check it”: a lore or canon check, not a Steam store lookup.
_VERIFY_ASK_RE = re.compile(
    r"\b(?:"
    r"перевіряй(?:те)?|"
    r"перевір(?:те|ити|и)?|"
    r"check(?:\s+it)?|"
    r"verify"
    r")\b",
    re.IGNORECASE,
)
_VERIFY_SKIP_MAX_WORDS = 5


def looks_like_verify_ask(text: str) -> bool:
    """True when the user is asking Yuko to check or verify a claim."""
    return bool(_VERIFY_ASK_RE.search(text or ""))


def topic_for_verify_ask(
    lines: list[str],
    *,
    current_text: str = "",
    reply_text: str = "",
    classified_query: str | None = None,
) -> str:
    """Topic for a bare check: replied lore, a classified subject, or recent talk."""
    replied = " ".join((reply_text or "").split()).strip()
    if len(replied.split()) > _VERIFY_SKIP_MAX_WORDS and not looks_like_verify_ask(replied):
        return replied[:_MAX_QUERY_CHARS]
    current = " ".join((current_text or "").split()).casefold()
    best = ""
    for raw in lines:
        line = " ".join((raw or "").split()).strip()
        if not line:
            continue
        if current and line.casefold() == current:
            continue
        if looks_like_verify_ask(line) or looks_like_search_ask(line):
            continue
        if len(line.split()) <= _VERIFY_SKIP_MAX_WORDS:
            continue
        if len(line) > len(best):
            best = line
    if best:
        return best[:_MAX_QUERY_CHARS]
    query = " ".join((classified_query or "").split()).strip()
    if query and not looks_like_verify_ask(query):
        return query[:_MAX_QUERY_CHARS]
    return ""


def contentful_search_query(text: str | None) -> str:
    """Topic left after dropping search-command words, bot names, and punctuation."""
    cleaned = normalize_query(text or "")
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) < 2:
        return ""
    return cleaned[:_MAX_QUERY_CHARS]


def topic_from_recent_user_lines(lines: list[str], *, current_text: str = "") -> str:
    """Pick a search topic from earlier user lines in this chat.

    Prefer a recent question or current-info ask (Habib’s pyramid question)
    over a later meta aside. Skip the current message and bare search asks.
    """
    current = " ".join((current_text or "").split()).casefold()
    candidates: list[tuple[str, str]] = []
    for raw in lines:
        line = " ".join((raw or "").split()).strip()
        if not line:
            continue
        if current and line.casefold() == current:
            continue
        if looks_like_search_ask(line) and not contentful_search_query(line):
            continue
        topic = contentful_search_query(line) or line
        if len(topic) < 2:
            continue
        candidates.append((topic[:_MAX_QUERY_CHARS], line))
    if not candidates:
        return ""
    for topic, line in candidates:
        if "?" in line or "？" in line or _QUESTIONISH_RE.search(line):
            return topic
        if looks_like_current_info_ask(line) or looks_like_entity_ask(line):
            return topic
    return candidates[0][0]


WEB_GROUNDING_NOTE = (
    "[Answer only from the live web results in this turn. "
    "Do not treat conspiracy, rumor, or unverified claims as confirmed facts. "
    "If the results do not support a claim, say it is unconfirmed. "
    "Do not say you searched unless this search block is present.]"
)

WEB_SEARCH_EMPTY_QUERY = (
    "[Web search was requested, but there is no topic to look up. "
    "Ask what to search. Do not claim you searched.]"
)

WEB_SEARCH_UNAVAILABLE = (
    "[Web search is unavailable right now. Do not claim you searched.]"
)
