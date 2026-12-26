"""Poster / official-art asks, including follow-ups that reuse a recent character.

A bare «Давай арт» or «Так скинь сюди» has no name of its own. The subject
then comes from the character already chosen in recent talk, not from leftover
imperatives such as «Давай».
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from yuko.integrations.catalog_names import (
    default_genshin_name_resolver,
    default_starrail_name_resolver,
    default_warhammer40k_name_resolver,
    normalize_name_key,
)
from yuko.services.entity_lookup import _BOT_NOISE

_FRANCHISE_RESOLVERS = (
    default_genshin_name_resolver(),
    default_starrail_name_resolver(),
    default_warhammer40k_name_resolver(),
)

_FILLER_QUERY_WORDS = frozenset(
    {
        "давай",
        "давайте",
        "так",
        "ну",
        "ось",
        "же",
        "ок",
        "окей",
        "ok",
        "okay",
        "please",
        "come",
        "on",
        "yes",
        "go",
        "ahead",
        "just",
        "then",
        "now",
        "сюди",
        "here",
        "це",
        "it",
        "that",
        "this",
        "арт",
        "art",
        "фото",
        "photo",
        "photos",
        "постер",
        "poster",
        "картинка",
        "картинку",
        "image",
        "images",
        "picture",
        "офіційний",
        "офіційна",
        "official",
    }
)

_SEND_VERB = r"(?:скинь|закинь|надішли|кинь|send|drop)"
_SEND_HERE_RE = re.compile(
    rf"(?i)^\s*(?:ну|так|ок|окей|ok|okay|please|будь\s*ласка)?\s*"
    rf"{_SEND_VERB}\s+"
    rf"(?:(?:це|it|that|арт|art|фото|photo|постер|poster)\s+)?"
    rf"(?:сюди|here)"
    rf"(?:\s+(?:будь\s*ласка|please))?"
    rf"[\s!.…]*$"
)

_ART_CLAIM = re.compile(
    r"(?i)(?:"
    r"(?:^|[.!?…]\s*)(?:ось|here(?:'?s| is))\s+"
    r"(?:the\s+)?(?:офіційн\w*\s+|official\s+)?"
    r"(?:арт|art|постер|poster)\b"
    r")"
)
_CANNOT_ATTACH = re.compile(
    r"(?i)(?:"
    r"не\s+можу\s+(?:прикріпити|надіслати|скинути|підкинути)|"
    r"cannot\s+(?:attach|send)|"
    r"can'?t\s+(?:attach|send)|"
    r"unable\s+to\s+(?:attach|send)"
    r")"
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")


def looks_like_send_here_ask(text: str) -> bool:
    """True for a short «скинь сюди» follow-up with no new subject."""
    cleaned = _BOT_NOISE.sub(" ", text or "")
    body = " ".join(cleaned.split())
    return bool(body) and _SEND_HERE_RE.fullmatch(body) is not None


def is_filler_poster_query(query: str | None) -> bool:
    """True when leftover poster text is only imperatives / send-here filler."""
    tokens = [part for part in re.findall(r"\w+", query or "", flags=re.UNICODE)]
    if not tokens:
        return True
    return all(token.casefold() in _FILLER_QUERY_WORDS or len(token) < 2 for token in tokens)


def franchise_names_mentioned(text: str) -> tuple[str, ...]:
    """Distinct franchise catalog names mentioned in one chat line."""
    found: list[str] = []
    seen: set[str] = set()
    for resolver in _FRANCHISE_RESOLVERS:
        for name in resolver.mentioned_names(text):
            key = normalize_name_key(name)
            if key and key not in seen:
                seen.add(key)
                found.append(name)
    return tuple(found)


def recent_catalog_subject(
    lines: Sequence[str],
    *,
    current_text: str = "",
) -> str | None:
    """Newest recent line that names exactly one catalog character."""
    current = " ".join((current_text or "").split()).casefold()
    for raw in lines:
        line = " ".join((raw or "").split()).strip()
        if not line:
            continue
        if current and line.casefold() == current:
            continue
        if looks_like_send_here_ask(line):
            continue
        names = franchise_names_mentioned(line)
        if len(names) == 1:
            return names[0]
    return None


def claims_official_art(text: str) -> bool:
    """True when the reply claims art/poster was shown, or that she cannot attach it."""
    body = text or ""
    return bool(_ART_CLAIM.search(body) or _CANNOT_ATTACH.search(body))


def honest_art_reply_text(text: str, *, unavailable: str) -> str:
    """Drop false art claims and cannot-attach lines when no photo went out."""
    if not claims_official_art(text):
        return text or ""
    kept: list[str] = []
    for sentence in _SENTENCE_SPLIT.split((text or "").strip()):
        piece = sentence.strip()
        if not piece:
            continue
        if _ART_CLAIM.search(piece) or _CANNOT_ATTACH.search(piece):
            continue
        if not re.search(r"\w", piece, flags=re.UNICODE):
            continue
        kept.append(piece)
    cleaned = " ".join(kept).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    notice = (unavailable or "").strip()
    if not cleaned:
        return notice
    if notice and notice.lower() not in cleaned.lower():
        return f"{cleaned}\n\n{notice}"
    return cleaned
