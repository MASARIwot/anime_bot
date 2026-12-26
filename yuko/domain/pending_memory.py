"""Keep a fact that still needs Save / Skip out of the group reply.

Ordinary quiet saves may still be acknowledged. Direct chats keep the
model reply. Domain only — no I/O.
"""

from __future__ import annotations

import re

_APOSTROPHES = "'’ʼ"
_GROUP_CHATS = frozenset({"group", "supergroup"})
_MIN_TOKEN = 3
_PREFIX_TOKEN = 5
_MAX_INFLECTION = 3
_VOWEL_ENDINGS = frozenset("аяоеь")
_SHORT_ENDINGS = frozenset({"і", "ю", "е", "у", "ї", "єю", "ею", "ою"})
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
        "його",
        "її",
        "мене",
        "тобі",
        "your",
        "have",
        "that",
        "this",
        "with",
        "from",
    }
)

_WORD = rf"[\w{_APOSTROPHES}]"
_SAVED_CLAIM = re.compile(
    rf"(?:"
    rf"(?<!{_WORD})запам'?ятала(?!{_WORD})|"
    rf"(?<!{_WORD})запам'?ятав(?!{_WORD})|"
    rf"(?<!{_WORD})зберегла(?!{_WORD})|"
    rf"(?<!{_WORD})зберіг(?!{_WORD})|"
    rf"(?<!{_WORD})збережено(?!{_WORD})|"
    rf"(?<!{_WORD})записала(?!{_WORD})|"
    rf"(?<!{_WORD})записав(?!{_WORD})|"
    rf"(?<!{_WORD})зафіксувала(?!{_WORD})|"
    rf"(?<!{_WORD})зафіксував(?!{_WORD})|"
    rf"(?<!{_WORD})i(?:'ve| have) remembered(?!{_WORD})|"
    rf"(?<!{_WORD})i remembered(?!{_WORD})|"
    rf"(?<!{_WORD})i(?:'ve| have) saved(?!{_WORD})|"
    rf"(?<!{_WORD})i saved(?!{_WORD})|"
    rf"(?<!{_WORD})i(?:'ve| have) noted(?!{_WORD})|"
    rf"(?<!{_WORD})i noted(?!{_WORD})|"
    rf"(?<!{_WORD})saved (?:it|that|this)(?!{_WORD})|"
    rf"(?<!{_WORD})noted (?:it|that|this)(?!{_WORD})|"
    rf"(?<!{_WORD})i(?:'ll| will) remember(?!{_WORD})|"
    rf"(?<!{_WORD})got it[,.]?\s+saved(?!{_WORD})|"
    rf"(?:^|[.!?]\s+)(?:saved|remembered|noted)(?!{_WORD})"
    rf")",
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


def _phrase_pattern(phrase: str) -> re.Pattern[str] | None:
    folded = _fold(phrase).strip()
    if len(folded) < 2:
        return None
    parts = [re.escape(part) for part in folded.split() if part]
    if not parts:
        return None
    body = r"\s+".join(parts)
    return re.compile(rf"(?<!{_WORD}){body}(?!{_WORD})")


def _token_matches(fact_token: str, reply_token: str) -> bool:
    if reply_token == fact_token:
        return True
    if len(fact_token) >= _PREFIX_TOKEN and reply_token.startswith(fact_token):
        extra = reply_token[len(fact_token) :]
        return 0 < len(extra) <= _MAX_INFLECTION
    if fact_token[-1] not in _VOWEL_ENDINGS:
        return False
    stem = fact_token[:-1]
    if not reply_token.startswith(stem):
        return False
    extra = reply_token[len(stem) :]
    if not extra or len(extra) > _MAX_INFLECTION:
        return False
    if len(stem) >= 3:
        return True
    return extra in _SHORT_ENDINGS


def _contains_phrase(haystack: str, needle: str) -> bool:
    pattern = _phrase_pattern(needle)
    return bool(pattern and pattern.search(haystack))


class PendingMemoryReplyPolicy:
    """Rewrite a group reply that restates or claims to have saved a pending fact."""

    def leaks(self, reply: str, pending: tuple[tuple[str, str], ...]) -> bool:
        blob = _fold(reply)
        if not blob.strip() or not pending:
            return False
        if _SAVED_CLAIM.search(blob):
            return True
        reply_tokens = _tokens(reply)
        for key, value in pending:
            if _contains_phrase(blob, key) or _contains_phrase(blob, value):
                return True
            for fact_token in _tokens(key) + _tokens(value):
                if any(_token_matches(fact_token, reply_token) for reply_token in reply_tokens):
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
