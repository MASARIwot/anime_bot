"""Recognise a chat line that calls Yuko by name or by @handle. No I/O."""

from __future__ import annotations

import re

# Her name and the Ukrainian case / diminutive forms people actually use.
# «Йоко» / «Yoko» are left out on purpose: «Йоко Оно» is not a call.
NAME_FORMS = (
    "yuko",
    "youko",
    "юко",
    "юка",
    "юку",
    "юкою",
    "юкочка",
    "юкочко",
    "юкочку",
    "юкочки",
    "юкочкою",
    "юкочці",
)


def _alternation(words: tuple[str, ...]) -> str:
    return "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))


class BotAddress:
    """Whole-word matcher for Yuko's name forms and her @handle.

    A form must stand alone between non-letters, so «падлюка», «гадюка»,
    «злюка» never call her, while «Юко, привіт» and «Юко-тян» do.
    """

    def __init__(self, forms: tuple[str, ...] = NAME_FORMS) -> None:
        names = _alternation(forms)
        self._name = re.compile(rf"(?<!\w)(?:{names})(?!\w)", re.IGNORECASE)
        self._noise = re.compile(rf"@?(?<!\w)(?:{names})(?:_bot)?(?!\w)", re.IGNORECASE)

    def names(self, text: str | None) -> bool:
        """True when the line uses one of her name forms as a word."""
        return bool(self._name.search(text or ""))

    def handles(self, text: str | None, username: str | None) -> bool:
        """True when the line carries ``@username`` as a whole handle."""
        handle = (username or "").lstrip("@")
        if not handle:
            return False
        pattern = rf"(?<!\w)@{re.escape(handle)}(?!\w)"
        return bool(re.search(pattern, text or "", re.IGNORECASE))

    def strip(self, text: str | None) -> str:
        """Drop her name forms and ``@yuko_bot``-style handles from the line."""
        return self._noise.sub(" ", text or "")


YUKO = BotAddress()
