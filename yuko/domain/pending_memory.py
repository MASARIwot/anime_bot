"""Keep a fact that still needs Save / Skip out of the group reply.

Ordinary quiet saves may still be acknowledged. Direct chats keep the
model reply. Domain only — no I/O.
"""

from __future__ import annotations

import re

_APOSTROPHES = "'’ʼ"
_GROUP_CHATS = frozenset({"group", "supergroup"})
_MIN_TOKEN = 2
_VOWEL_ENDINGS = frozenset("аяоеьїє")
_LATIN_PLURALS = frozenset({"s", "es", "'s"})
_LATIN_DERIVED = frozenset({"ed", "ing", "ly", "er", "est"})
_LATIN_MIN_STEM = 4
_LATIN_PLURAL_MIN = 3
_CROSS_MIN = 5
_PLURAL_BLOCK = frozenset({"news", "series", "species"})
_CROSS_BLOCK = frozenset(
    {
        "big",
        "drug",
        "hat",
        "kit",
        "list",
        "more",
        "original",
        "pan",
        "park",
        "plan",
        "port",
        "rich",
        "rot",
        "sad",
        "sir",
        "son",
        "tip",
        "tom",
        "bank",
    }
)
_DIMINUTIVES = ("чик", "щик", "ик", "ок", "ек", "єк")
_PALATAL = str.maketrans({"з": "г", "ц": "к", "с": "х"})
_VOCATIVE_PALATAL = str.maketrans({"ж": "г", "ч": "к", "ш": "х"})
_DIGIT_RUN = re.compile(r"\d+")
_DIGIT_GROUP_SEP = re.compile(r"^[\s,./_()–—−-]+$")
_CYRILLIC_SUFFIXES = frozenset(
    {
        "а",
        "я",
        "у",
        "ю",
        "і",
        "ї",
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
        "an",
        "as",
        "at",
        "be",
        "by",
        "do",
        "he",
        "if",
        "in",
        "is",
        "it",
        "me",
        "my",
        "no",
        "of",
        "on",
        "or",
        "so",
        "to",
        "up",
        "us",
        "we",
        "am",
        "go",
        "аж",
        "де",
        "зі",
        "із",
        "їй",
        "їм",
        "їх",
        "та",
        "те",
        "ти",
        "ті",
        "ці",
        "ця",
        "би",
        "бо",
        "ви",
        "від",
        "до",
        "же",
        "за",
        "ми",
        "на",
        "не",
        "ні",
        "ну",
        "під",
        "по",
        "то",
        "це",
        "цю",
    }
)

_WORD = rf"[\w{_APOSTROPHES}]"
_SAVED_CLAIM = re.compile(
    rf"(?:"
    rf"(?<!{_WORD})запам'?ятала(?!{_WORD})|"
    rf"(?<!{_WORD})запам'?ятав(?!{_WORD})|"
    rf"(?<!{_WORD})запам'?ятаю(?!{_WORD})|"
    rf"(?<!{_WORD})запам'?ятаємо(?!{_WORD})|"
    rf"(?<!{_WORD})збережу(?!{_WORD})|"
    rf"(?<!{_WORD})збережемо(?!{_WORD})|"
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
    rf"(?<!{_WORD})i(?:'ll| will) save(?!{_WORD})|"
    rf"(?<!{_WORD})got it[,.]?\s+saved(?!{_WORD})|"
    rf"(?:^|[,.!?]\s+)(?:saved|remembered|noted)(?!{_WORD})"
    rf")",
    re.IGNORECASE,
)

_TOKEN = re.compile(rf"[\w{_APOSTROPHES}]+", re.UNICODE)
_LATIN = re.compile(r"^[a-z]+$")
_CYRILLIC = re.compile(r"^[а-яіїєґ']+$")
_UA_LATIN = {
    "а": ("a",),
    "б": ("b",),
    "в": ("v",),
    "г": ("h", "g"),
    "ґ": ("g",),
    "д": ("d",),
    "е": ("e",),
    "є": ("ie", "ye"),
    "ж": ("zh",),
    "з": ("z",),
    "и": ("y", "i"),
    "і": ("i",),
    "ї": ("i", "yi"),
    "й": ("i", "y"),
    "к": ("k",),
    "л": ("l",),
    "м": ("m",),
    "н": ("n",),
    "о": ("o",),
    "п": ("p",),
    "р": ("r",),
    "с": ("s",),
    "т": ("t",),
    "у": ("u",),
    "ф": ("f",),
    "х": ("kh", "h"),
    "ц": ("ts",),
    "ч": ("ch",),
    "ш": ("sh",),
    "щ": ("shch",),
    "ь": ("",),
    "ю": ("iu", "yu"),
    "я": ("ia", "ya"),
    "'": ("",),
}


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


def _latinizations(token: str) -> frozenset[str]:
    if _LATIN.fullmatch(token):
        return frozenset({token})
    if not _CYRILLIC.fullmatch(token):
        return frozenset()
    forms = {""}
    for char in token:
        options = _UA_LATIN.get(char)
        if not options:
            return frozenset()
        forms = {prefix + option for prefix in forms for option in options}
        if len(forms) > 32:
            break
    return frozenset(form for form in forms if form and _LATIN.fullmatch(form))


def _add_stem(found: set[str], token: str, suffix: str, minimum: int) -> None:
    if token.endswith(suffix) and len(token) - len(suffix) >= minimum:
        found.add(token[: -len(suffix)])


def _cyrillic_stems(token: str) -> frozenset[str]:
    found = {token}
    for suffix in _CYRILLIC_SUFFIXES:
        minimum = 2 if len(suffix) == 1 else _MIN_TOKEN
        _add_stem(found, token, suffix, minimum)
    if token[-1] in _VOWEL_ENDINGS | {"й"} and len(token) >= _MIN_TOKEN:
        found.add(token[:-1])
    if token.endswith(("і", "ї")) and len(token) >= 3:
        stem = token[:-1]
        found.add(stem)
        if stem[-1] in "зцс":
            found.add(stem[:-1] + stem[-1].translate(_PALATAL))
    for stem in tuple(found):
        if "є" in stem:
            found.add(stem.replace("є", "ї"))
    return frozenset(stem for stem in found if len(stem) >= 2)


def _latin_stems(token: str) -> frozenset[str]:
    found = {token}
    if token not in _PLURAL_BLOCK and not token.endswith("ss"):
        for suffix in _LATIN_PLURALS:
            _add_stem(found, token, suffix, _LATIN_PLURAL_MIN)
    for suffix in _LATIN_DERIVED:
        _add_stem(found, token, suffix, _LATIN_MIN_STEM)
    if token.endswith("d") and len(token) - 1 >= _LATIN_MIN_STEM and token[-2] == "e":
        found.add(token[:-1])
    if token.endswith("r") and len(token) - 1 >= _LATIN_MIN_STEM and token[-2] == "e":
        found.add(token[:-1])
    return frozenset(found)


def _script(token: str) -> str:
    if _LATIN.fullmatch(token):
        return "latin"
    if _CYRILLIC.fullmatch(token):
        return "cyrillic"
    return "other"


def _diminutive_stems(token: str) -> frozenset[str]:
    found = set(_cyrillic_stems(token))
    for stem in tuple(found):
        if "і" in stem:
            found.add(stem.replace("і", "о"))
    return frozenset(found)


def _diminutive_match(fact_token: str, reply_token: str) -> bool:
    for stem in _diminutive_stems(fact_token):
        if len(stem) < 3 or not reply_token.startswith(stem):
            continue
        extra = reply_token[len(stem) :]
        for ending in _DIMINUTIVES:
            if extra == ending:
                return True
            if extra.startswith(ending) and extra[len(ending) :] in _CYRILLIC_SUFFIXES:
                return True
    return False


def _nominative_guesses(token: str) -> frozenset[str]:
    found: set[str] = set()
    if len(token) < 3:
        return frozenset()
    if token.endswith(("і", "ї")):
        found.update({token[:-1] + "а", token[:-1] + "я"})
    elif token.endswith("у"):
        found.add(token[:-1] + "а")
    elif token.endswith("ю"):
        found.add(token[:-1] + "я")
    elif token.endswith(("ою", "ею", "єю")):
        found.update({token[:-2] + "а", token[:-2] + "я"})
    return frozenset(found)


def _vocative_base(token: str) -> str | None:
    if token.endswith(("же", "че", "ше")) and len(token) >= 5:
        base = token[:-2] + token[-2].translate(_VOCATIVE_PALATAL)
        if len(base) >= 4:
            return base
    return None


def _comparative_of(base: str, other: str) -> bool:
    adjective = base + "ий"
    return other == adjective or adjective in _cyrillic_stems(other)


def _cyrillic_name_forms(token: str) -> frozenset[str]:
    found = set(_cyrillic_stems(token))
    base = _vocative_base(token)
    if base:
        found.add(base)
        found.update(_cyrillic_stems(base))
    return frozenset(found)


def _cyrillic_cross_stems(token: str) -> frozenset[str]:
    found = set(_cyrillic_name_forms(token))
    found.update(_nominative_guesses(token))
    for stem in tuple(found):
        for ending in _DIMINUTIVES:
            if stem.endswith(ending) and len(stem) - len(ending) >= _CROSS_MIN:
                found.add(stem[: -len(ending)])
    return frozenset(found)


def _cross_forms(token: str, *, long_only: bool) -> frozenset[str]:
    found: set[str] = set()
    if _script(token) == "cyrillic":
        stems = _cyrillic_cross_stems(token)
    else:
        stems = _latin_stems(token)
    for stem in stems:
        for latin in _latinizations(stem):
            if long_only and len(latin) < 4:
                continue
            if not long_only and len(latin) < 2:
                continue
            found.add(latin)
            if long_only and latin[-1] in "aeiouy" and len(latin) >= _CROSS_MIN:
                found.add(latin[:-1])
    return frozenset(found)


def _cross_blocked(latin: str) -> bool:
    return bool(_latin_stems(latin) & _CROSS_BLOCK) or latin in _CROSS_BLOCK


def _cross_match(fact_token: str, reply_token: str) -> bool:
    latin = fact_token if _script(fact_token) == "latin" else reply_token
    if _cross_blocked(latin):
        return False
    long_only = len(latin) >= _CROSS_MIN
    if not long_only and len(latin) < 3:
        return False
    return bool(
        _cross_forms(fact_token, long_only=long_only)
        & _cross_forms(reply_token, long_only=long_only)
    )


def _token_matches(fact_token: str, reply_token: str) -> bool:
    reply_token = _bare(reply_token)
    fact_token = _bare(fact_token)
    if reply_token == fact_token:
        return True
    fact_script = _script(fact_token)
    reply_script = _script(reply_token)
    if fact_script == "cyrillic" and reply_script == "cyrillic":
        fact_forms = _cyrillic_name_forms(fact_token)
        reply_forms = _cyrillic_name_forms(reply_token)
        fact_base = _vocative_base(fact_token)
        reply_base = _vocative_base(reply_token)
        if fact_base and _comparative_of(fact_base, reply_token):
            fact_forms = _cyrillic_stems(fact_token)
        if reply_base and _comparative_of(reply_base, fact_token):
            reply_forms = _cyrillic_stems(reply_token)
        return bool(fact_forms & reply_forms) or (
            _diminutive_match(fact_token, reply_token)
            or _diminutive_match(reply_token, fact_token)
        )
    if fact_script == "latin" and reply_script == "latin":
        return bool(_latin_stems(fact_token) & _latin_stems(reply_token))
    if {fact_script, reply_script} == {"latin", "cyrillic"}:
        return _cross_match(fact_token, reply_token)
    return False


def _contains_phrase(haystack: str, needle: str) -> bool:
    pattern = _phrase_pattern(needle)
    return bool(pattern and pattern.search(haystack))


def _digit_sequences(text: str) -> tuple[str, ...]:
    blob = text or ""
    groups = list(_DIGIT_RUN.finditer(blob))
    found: list[str] = []

    def add(digits: str) -> None:
        if len(digits) >= 4 and digits not in found:
            found.append(digits)

    index = 0
    while index < len(groups):
        cursor = index
        while cursor + 1 < len(groups):
            between = blob[groups[cursor].end() : groups[cursor + 1].start()]
            if not between or not _DIGIT_GROUP_SEP.fullmatch(between):
                break
            cursor += 1
        digits = ""
        for start in range(index, cursor + 1):
            digits = ""
            for end in range(start, cursor + 1):
                digits += groups[end].group()
                add(digits)
        index = cursor + 1
    return tuple(found)


def _digit_leak(field: str, reply: str) -> bool:
    for pending_digits in _digit_sequences(field):
        for reply_digits in _digit_sequences(reply):
            if pending_digits == reply_digits:
                return True
            if len(pending_digits) >= 7 and len(reply_digits) >= 7:
                shorter, longer = sorted((pending_digits, reply_digits), key=len)
                if longer.endswith(shorter):
                    return True
    return False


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
            if _digit_leak(key, blob) or _digit_leak(value, blob):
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
