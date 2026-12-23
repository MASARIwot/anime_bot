"""Keep a /search take grounded in the returned snippets. No I/O."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

TAKE_MAX_CHARS = 180
_HTML = re.compile(r"<[^>]+>")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?…])\s+")
_TOKEN = re.compile(r"[0-9]+(?:[.,][0-9]+)?|[^\W\d_]{3,}", re.UNICODE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_STEM = 4

# Café voice and function words may appear without being in a snippet.
_VOICE = frozenset(
    {
        "юко",
        "yuko",
        "знайшла",
        "знайшов",
        "коротко",
        "схоже",
        "здається",
        "ось",
        "тут",
        "там",
        "джерела",
        "джерелах",
        "результати",
        "пошук",
        "пише",
        "пишуть",
        "кажуть",
        "видно",
        "про",
        "для",
        "або",
        "але",
        "якщо",
        "коли",
        "що",
        "це",
        "цей",
        "ця",
        "ці",
        "той",
        "так",
        "ще",
        "вже",
        "теж",
        "лише",
        "тільки",
        "є",
        "немає",
        "нема",
        "found",
        "here",
        "look",
        "looks",
        "seems",
        "sources",
        "results",
        "search",
        "says",
        "shows",
        "about",
        "from",
        "with",
        "that",
        "this",
        "these",
        "those",
        "there",
        "have",
        "has",
        "the",
        "and",
        "for",
        "but",
        "not",
    }
)


class SearchTakePolicy:
    """Accept one short sentence only when its facts sit in the snippets."""

    def snippets_from_hits(self, hits: Iterable[dict]) -> tuple[str, ...]:
        found: list[str] = []
        for hit in hits:
            snippet = " ".join(str(hit.get("snippet") or "").split())
            if snippet:
                found.append(snippet)
        return tuple(found)

    def accept(self, candidate: str, *, snippets: Sequence[str]) -> str | None:
        text = " ".join((candidate or "").split())
        evidence = " ".join(snippets).casefold()
        if not text or not evidence.strip():
            return None
        if _HTML.search(text) or len(text) > TAKE_MAX_CHARS:
            return None
        sentences = [part for part in _SENTENCE_SPLIT.split(text) if part]
        if len(sentences) != 1:
            return None
        for number in _NUMBER.findall(text):
            dotted = number.replace(",", ".")
            if number not in evidence and dotted not in evidence:
                return None
        content = 0
        for raw in _TOKEN.findall(text):
            token = raw.casefold().strip("'")
            if token in _VOICE or token.isdigit() or _NUMBER.fullmatch(token):
                continue
            if len(token) < 3:
                continue
            content += 1
            stemmed = len(token) >= _STEM and token[:_STEM] in evidence
            if token not in evidence and not stemmed:
                return None
        if content == 0:
            return None
        return text
