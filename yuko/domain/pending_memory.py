"""Keep a fact that still needs Save / Skip out of the group reply.

Ordinary quiet saves may still be acknowledged. Direct chats keep the
model reply. Domain only — no I/O.
"""

from __future__ import annotations

import re

_APOSTROPHES = "'’ʼ"
_GROUP_CHATS = frozenset({"group", "supergroup"})
_MIN_TOKEN = 5
_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "being",
        "could",
        "maybe",
        "might",
        "please",
        "should",
        "their",
        "there",
        "these",
        "those",
        "would",
        "можливо",
        "ласка",
        "колись",
        "просто",
        "також",
        "цього",
        "цьому",
        "якийсь",
        "якась",
        "якесь",
    }
)

_SAVED_CLAIM = re.compile(
    r"(?:"
    r"запам'?ятала|"
    r"запам'?ятав|"
    r"зберегла|"
    r"зберіг|"
    r"збережено|"
    r"записала|"
    r"записав|"
    r"зафіксувала|"
    r"зафіксував|"
    r"i(?:'ve| have) remembered|"
    r"i remembered|"
    r"i(?:'ve| have) saved|"
    r"i saved|"
    r"saved (?:it|that|this)|"
    r"noted (?:it|that|this)|"
    r"i(?:'ll| will) remember"
    r")",
    re.IGNORECASE,
)

_TOKEN = re.compile(rf"[\w{_APOSTROPHES}]+", re.UNICODE)


def _fold(text: str) -> str:
    return (text or "").replace("’", "'").replace("ʼ", "'").casefold()


def _tokens(text: str) -> tuple[str, ...]:
    found: list[str] = []
    for raw in _TOKEN.findall(_fold(text).replace("_", " ")):
        token = raw.strip("'")
        if len(token) < _MIN_TOKEN or token in _STOPWORDS:
            continue
        if token not in found:
            found.append(token)
    return tuple(found)


def _contains_phrase(haystack: str, needle: str) -> bool:
    phrase = _fold(needle).strip()
    if len(phrase) < 2:
        return False
    return phrase in haystack


class PendingMemoryReplyPolicy:
    """Rewrite a group reply that restates or claims to have saved a pending fact."""

    def leaks(self, reply: str, pending: tuple[tuple[str, str], ...]) -> bool:
        blob = _fold(reply)
        if not blob.strip() or not pending:
            return False
        if _SAVED_CLAIM.search(blob):
            return True
        for key, value in pending:
            if _contains_phrase(blob, key) or _contains_phrase(blob, value):
                return True
            for token in _tokens(key) + _tokens(value):
                if re.search(
                    rf"(?<![\w{_APOSTROPHES}]){re.escape(token)}(?![\w{_APOSTROPHES}])",
                    blob,
                ):
                    return True
        return False

    def fit(
        self,
        reply: str,
        *,
        pending: tuple[tuple[str, str], ...],
        chat_type: str,
        hold: str,
    ) -> str:
        if chat_type not in _GROUP_CHATS or not pending:
            return reply
        if not self.leaks(reply, pending):
            return reply
        return hold
