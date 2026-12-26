"""Which tarot cards a piece of model text names. Pure, no I/O."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from yuko.data.tarot import TarotCard

_APOSTROPHES = str.maketrans({"’": "'", "ʼ": "'"})
# Case endings a model may put on a Ukrainian title word («Королеву», «Тузом»).
_ENDINGS = (
    "ами|ями|ові|еві|ого|ому|ою|ею|єю|ом|ем|єм|ів|їв|ам|ям|ах|ях|им|ім|ій|ої|ий|их|"
    "а|я|у|ю|і|ї|е|є|о|и|ь|й|'s|s"
)
_SOFT_TAIL = "аяоеєьйіиїю"


def _word_pattern(word: str) -> str:
    stem = word[:-1] if len(word) > 3 and word[-1] in _SOFT_TAIL else word
    return f"{re.escape(stem)}(?:{_ENDINGS})?"


def _title_pattern(title: str) -> re.Pattern[str]:
    words = title.translate(_APOSTROPHES).split()
    if len(words) > 1 and words[0] == "The":
        words = words[1:]
    body = r"\s+".join(_word_pattern(word) for word in words)
    return re.compile(rf"(?<![\w']){body}(?![\w'])")


class TarotCardMentions:
    """Find dealt cards a text leaves out, and cards it names from outside the spread.

    A card counts as named by its Ukrainian or English title, in any case ending.
    ``language`` narrows a dealt card to the title in that language.
    """

    def __init__(self, cards: Iterable[TarotCard]) -> None:
        self._titles: dict[str, dict[str, re.Pattern[str]]] = {}
        for card in cards:
            self._titles[card.key] = {
                "uk": _title_pattern(card.title_uk),
                "en": _title_pattern(card.title_en),
            }

    def missing(
        self, text: str, keys: Sequence[str], *, language: str | None = None
    ) -> tuple[str, ...]:
        """Dealt card keys the text never names, in dealt order."""
        body = _normalized(text)
        return tuple(key for key in keys if not self._named(body, key, language=language))

    def named(self, text: str, keys: Sequence[str]) -> tuple[str, ...]:
        """Dealt card keys the text names, in dealt order."""
        body = _normalized(text)
        return tuple(key for key in keys if self._named(body, key, language=None))

    def masked(self, text: str, keys: Sequence[str]) -> str:
        """The text with every dealt card title blanked out."""
        masked = _normalized(text)
        for key in set(keys):
            for pattern in self._titles.get(key, {}).values():
                masked = pattern.sub(" ", masked)
        return masked

    def names_other_card(self, text: str, keys: Sequence[str]) -> bool:
        """True when the text names a card that was not dealt."""
        masked = self.masked(text, keys)
        dealt = set(keys)
        return any(
            pattern.search(masked)
            for key, patterns in self._titles.items()
            if key not in dealt
            for pattern in patterns.values()
        )

    def _named(self, body: str, key: str, *, language: str | None) -> bool:
        patterns = self._titles.get(key)
        if not patterns:
            return False
        if language in patterns:
            return patterns[language].search(body) is not None
        return any(pattern.search(body) for pattern in patterns.values())


def _normalized(text: str) -> str:
    return (text or "").translate(_APOSTROPHES).strip()


_CAPTION_VERDICT = re.compile(
    r"(?:Відповідь|Answer)\s+(?:на|to)\s+[«“\"](.+?)[»”\"]\s*:\s*"
    r"(так|радше ні|можливо, але не одразу|yes|rather no|maybe, but not right away)\b",
    re.IGNORECASE | re.DOTALL,
)
_REFUSES_YES_NO = re.compile(
    r"(?:"
    r"не дають надійної відповіді\s*[«\"']?так[»\"']?\s*чи\s*[«\"']?ні|"
    r"немає надійної відповіді\s*[«\"']?так[»\"']?\s*чи\s*[«\"']?ні|"
    r"не дають відповіді\s*[«\"']?так[»\"']?\s*чи\s*[«\"']?ні|"
    r"не можна сказати ні так ні ні|"
    r"no reliable\s+[«\"'“”]?yes[»\"'“”]?(?:\s*/\s*|\s+or\s+)[«\"'“”]?no[»\"'“”]?|"
    r"(?:cannot|can['’ʼ]?t|can not)\s+(?:give|offer)\s+a\s+reliable\s+"
    r"[«\"'“”]?yes[»\"'“”]?(?:\s*/\s*|\s+or\s+)[«\"'“”]?no[»\"'“”]?|"
    r"neither\s+[«\"'“”]?yes[»\"'“”]?\s+nor\s+[«\"'“”]?no[»\"'“”]?"
    r")",
    re.IGNORECASE,
)
_HARD_NO = re.compile(r"(?<![\w])(?:радше ні|rather no)(?![\w])", re.IGNORECASE)
_MAYBE_VERDICT = re.compile(
    r"можливо, але не одразу|maybe, but not right away",
    re.IGNORECASE,
)
_YES_VERDICT = re.compile(
    r"(?:"
    r"(?:відповідь|answer)\s*[:\-—]?\s*(?:так|yes)\b|"
    r"(?:^|[.!?]\s+)(?:так|yes)\s*[.!:]"
    r")",
    re.IGNORECASE,
)
_NEGATED_YES = re.compile(
    r"(?<![\w])(?:не|not)\s+(?:так|yes)\b",
    re.IGNORECASE,
)


def caption_yes_no_verdict(answer: str) -> str | None:
    """The yes/no lean printed on the spread caption, if the answer line has one."""
    match = _CAPTION_VERDICT.search(answer or "")
    return None if match is None else match.group(2).casefold()


def _states_yes_verdict(text: str) -> bool:
    """A hard yes lean, not discourse «Так,» and not «відповідь не так»."""
    if _NEGATED_YES.search(text):
        stripped = _NEGATED_YES.sub(" ", text)
        return _YES_VERDICT.search(stripped) is not None
    return _YES_VERDICT.search(text) is not None


def contradicts_caption_verdict(text: str, caption_answer: str) -> bool:
    """True when a later reading refuses or reverses the caption's yes/no."""
    body = _normalized(text)
    caption = _normalized(caption_answer)
    verdict = caption_yes_no_verdict(caption)
    if verdict is None:
        return False
    if _REFUSES_YES_NO.search(body):
        return True
    hard_no = _HARD_NO.search(body) is not None
    hard_yes = _states_yes_verdict(body)
    keeps_maybe = _MAYBE_VERDICT.search(body) is not None
    if verdict in {"так", "yes"}:
        return hard_no
    if verdict in {"радше ні", "rather no"}:
        return hard_yes
    if verdict in {"можливо, але не одразу", "maybe, but not right away"}:
        if keeps_maybe and not hard_no:
            return False
        return hard_no or hard_yes
    return False
