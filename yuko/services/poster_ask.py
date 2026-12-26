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
_ART_OBJECT = r"(?:арт|art|фото|фотк\w*|постер|poster|зображен\w*|картинк\w*|images?|pictures?|photos?)"
_CANNOT_ATTACH = re.compile(
    r"(?i)(?:"
    rf"не\s+можу\s+(?:прикріпити|надіслати|скинути|підкинути).{{0,40}}{_ART_OBJECT}|"
    rf"(?:cannot|can'?t|unable\s+to)\s+(?:attach|send).{{0,40}}{_ART_OBJECT}"
    r")"
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
_ART_CONTEXT = re.compile(
    r"(?i)\b(?:"
    r"арт(?:а|у|ом|і|и|ів|ам|ами|ах|ы|ов|ам|ами|ах)?|"
    r"arts?|постери?|постер(?:а|у|ом|і|ів|ам|ами|ах)?|"
    r"posters?|фото|фотк\w*|зображен\w*|картинк\w*|"
    r"images?|pictures?|photos?"
    r")\b"
)
# Aliases that are also ordinary café words. Recent-talk reuse ignores them
# unless the same line also talks about art.
_COMMON_WORD_ALIASES = frozenset(
    {
        "sunday",
        "неділя",
        "неділі",
        "воскресенье",
        "сандей",
        "сандея",
        "blade",
        "блейд",
        "блэйд",
        "amber",
        "ембер",
        "амбер",
        "броня",
        "bronya",
    }
)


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


_COMMON_WORD_KEYS = frozenset(normalize_name_key(item) for item in _COMMON_WORD_ALIASES)


def _name_is_common_word(name: str) -> bool:
    return normalize_name_key(name) in _COMMON_WORD_KEYS


def recent_art_context(lines: Sequence[str], *, current_text: str = "") -> bool:
    """True when recent talk asked for, offered, or claimed art."""
    current = " ".join((current_text or "").split()).casefold()
    for raw in lines:
        line = " ".join((raw or "").split()).strip()
        if not line:
            continue
        if current and line.casefold() == current:
            continue
        if looks_like_send_here_ask(line):
            continue
        if _ART_CONTEXT.search(line) or claims_official_art(line):
            return True
    return False


def recent_catalog_subject(
    lines: Sequence[str],
    *,
    current_text: str = "",
) -> str | None:
    """Newest recent line that names exactly one catalog character.

    A newer line that names two characters stops the scan, so an older
    unique name cannot replace an unresolved choice.
    """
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
        if len(names) > 1:
            return None
        if len(names) == 1:
            name = names[0]
            if _name_is_common_word(name) and not _ART_CONTEXT.search(line):
                continue
            return name
    return None


def named_catalog_query(text: str, extracted: str | None) -> str | None:
    """Keep a real leftover title; recover a split name such as Є Лань."""
    leftover = (extracted or "").strip()
    named = franchise_names_mentioned(text)
    if leftover and not is_filler_poster_query(leftover):
        leftover_names = franchise_names_mentioned(leftover)
        if leftover_names or len(named) != 1:
            return leftover
        return named[0]
    if len(named) == 1:
        return named[0]
    return leftover or None


def claims_official_art(text: str) -> bool:
    """True when the reply claims art/poster was shown."""
    return bool(_ART_CLAIM.search(text or ""))


def claims_cannot_attach_art(text: str) -> bool:
    """True when the reply says she cannot attach or send art."""
    return bool(_CANNOT_ATTACH.search(text or ""))


def honest_art_reply_text(
    text: str,
    *,
    unavailable: str,
    drop_claims: bool = True,
) -> str:
    """Drop false art claims and cannot-attach lines when no photo went out."""
    if drop_claims:
        if not claims_official_art(text) and not claims_cannot_attach_art(text):
            return text or ""
    elif not claims_cannot_attach_art(text):
        return text or ""
    kept: list[str] = []
    for sentence in _SENTENCE_SPLIT.split((text or "").strip()):
        piece = sentence.strip()
        if not piece:
            continue
        if drop_claims and _ART_CLAIM.search(piece):
            continue
        if _CANNOT_ATTACH.search(piece):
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
