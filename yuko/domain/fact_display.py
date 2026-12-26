"""Show a remembered fact in the screen language. Storage keys stay internal."""

from __future__ import annotations

import re

_CYRILLIC = re.compile(r"[А-Яа-яІіЇїЄєҐґ]")
_LATIN = re.compile(r"[A-Za-z]")
_CAMEL = re.compile(r"([a-z0-9])([A-Z])")
_SEPARATORS = re.compile(r"[_-]+")
_SPACES = re.compile(r"\s+")


class FactDisplay:
    """Turn a stored key and value into a line a person can read."""

    def line(self, key: str, value: str, language: str) -> str:
        text = (value or "").strip()
        label = self.label(key, language)
        if label:
            return f"{label}: {text}"
        return text

    def label(self, key: str, language: str) -> str | None:
        human = self.humanize(key)
        if not human:
            return None
        has_cyrillic = bool(_CYRILLIC.search(human))
        has_latin = bool(_LATIN.search(human))
        if has_cyrillic and has_latin:
            return None
        if language == "en":
            if not has_latin or " " not in human:
                return None
            return human
        if has_cyrillic:
            return human
        return None

    def humanize(self, key: str) -> str:
        text = (key or "").strip()
        if not text:
            return ""
        text = _CAMEL.sub(r"\1 \2", text)
        text = _SEPARATORS.sub(" ", text)
        return _SPACES.sub(" ", text).strip()
