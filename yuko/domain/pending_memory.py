"""Keep a fact that still needs Save / Skip out of the group reply.

Ordinary quiet saves may still be acknowledged. Direct chats keep the
model reply. Domain only — no I/O.
"""

from __future__ import annotations

import re

_APOSTROPHES = "'’ʼ"
_GROUP_CHATS = frozenset({"group", "supergroup"})
_MIN_TOKEN = 3
_VOWEL_ENDINGS = frozenset("аяоеь")
_LATIN_SUFFIXES = frozenset({"s", "es", "'s"})
_CYRILLIC_SUFFIXES = frozenset(
    {
        "а",
        "я",
        "у",
        "ю",
        "і",
        "и",
        "е",
        "о",
        "ою",
        "ею",
        "єю",
        "ом",
        "ем",
        "єм",
        "им",
        "ім",
        "їм",
        "ам",
        "ям",
        "ах",
        "ях",
        "ів",
        "їв",
        "ові",
        "еві",
        "єві",
        "ами",
        "ями",
        "ого",
        "ому",
        "ої",
        "ій",
        "ий",
    }
)
_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "and",
        "are",
        "being",
        "but",
        "can",
        "could",
        "did",
        "for",
        "from",
        "had",
        "has",
        "have",
        "her",
        "him",
        "his",
        "its",
        "maybe",
        "might",
        "not",
        "our",
        "please",
        "she",
        "should",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "was",
        "were",
        "what",
        "when",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "але",
        "або",
        "без",
        "був",
        "була",
        "було",
        "вас",
        "вже",
        "він",
        "вона",
        "вони",
        "для",
        "його",
        "її",
        "колись",
        "ласка",
        "мене",
        "мені",
        "мій",
        "моя",
        "моє",
        "мої",
        "можливо",
        "нас",
        "поки",
        "при",
        "про",
        "просто",
        "так",
        "також",
        "там",
        "тебе",
        "тобі",
        "тут",
        "цей",
        "цього",
        "цьому",
        "чи",
        "ще",
        "що",
        "як",
        "якийсь",
        "якась",
        "якесь",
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
_LATIN = re.compile(r"^[a-z]+$")
_CYRILLIC = re.compile(r"^[а-яіїєґ']+$")
_UA_TO_LATIN = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "h",
        "ґ": "g",
        "д": "d",
        "е": "e",
        "є": "ie",
        "ж": "zh",
        "з": "z",
        "и": "y",
        "і": "i",
        "ї": "i",
        "й": "i",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "kh",
        "ц": "ts",
        "ч": "ch",
        "ш": "sh",
        "щ": "shch",
        "ь": "",
        "ю": "iu",
        "я": "ia",
        "'": "",
    }
)


def _fold(text: str) -> str:
    return (text or "").replace("’", "'").replace("ʼ", "'").casefold()


def _bare(token: str) -> str:
    if token.endswith("'s") and len(token) > 3:
        return token[:-2]
    return token


def _tokens(text: str) -> tuple[str, ...]:
    found: list[str] = []
    for raw in _TOKEN.findall(_fold(text).replace("_", " ")):
        token = _bare(raw.strip("'"))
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
    return re.compile(rf"(?<!{_WORD}){body}(?:'s)?(?!{_WORD})")


def _suffixes(token: str) -> frozenset[str]:
    if _LATIN.fullmatch(token):
        return _LATIN_SUFFIXES
    return _CYRILLIC_SUFFIXES


def _stems(token: str) -> frozenset[str]:
    found = {token}
    for suffix in sorted(_suffixes(token), key=len, reverse=True):
        if token.endswith(suffix) and len(token) - len(suffix) >= _MIN_TOKEN:
            found.add(token[: -len(suffix)])
    if token[-1] in _VOWEL_ENDINGS and len(token) > _MIN_TOKEN:
        found.add(token[:-1])
    return frozenset(found)


def _latinize(token: str) -> str | None:
    if _LATIN.fullmatch(token):
        return token
    if not _CYRILLIC.fullmatch(token):
        return None
    latin = token.translate(_UA_TO_LATIN)
    return latin if _LATIN.fullmatch(latin) else None


def _forms(token: str) -> frozenset[str]:
    found: set[str] = set()
    for stem in _stems(token):
        found.add(stem)
        latin = _latinize(stem)
        if latin and len(latin) >= _MIN_TOKEN:
            found.add(latin)
            if latin[-1] in "aeiouy" and len(latin) > _MIN_TOKEN:
                found.add(latin[:-1])
    return frozenset(found)


def _token_matches(fact_token: str, reply_token: str) -> bool:
    reply_token = _bare(reply_token)
    if reply_token == fact_token:
        return True
    return bool(_forms(fact_token) & _forms(reply_token))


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
