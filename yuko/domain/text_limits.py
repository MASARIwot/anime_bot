"""Telegram text budgets, measured the way Telegram counts them.

Telegram limits a message to 4096 and a media caption to 1024 characters of
*visible* text (after entity parsing), counted in UTF-16 code units. Slicing
prepared HTML at a fixed length can cut a tag or an entity in half, so:

* ``PlainTextSplitter`` cuts plain / Markdown-ish text **before** escaping,
  at the nicest boundary it can find (paragraph, line, sentence, word).
* ``HtmlSplitter`` splits trusted Telegram HTML by visible length, closing
  open tags at the end of a part and reopening them at the start of the next.

No I/O; presenters decide which budget applies.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

MESSAGE_LIMIT = 4096
CAPTION_LIMIT = 1024
ELLIPSIS = "…"

# Best boundary first. A break counts only in the back half of the budget.
_BREAKS = ("\n\n", "\n", ". ", "! ", "? ", "… ", "; ", ", ", " ")
_FENCE = re.compile(r"```([\w+-]*)")
_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*)[^>]*>")


def telegram_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _prefix_within(text: str, budget: int) -> int:
    """Longest prefix (in code points) whose UTF-16 length fits ``budget``."""
    used = 0
    for index, char in enumerate(text):
        used += 2 if ord(char) > 0xFFFF else 1
        if used > budget:
            return index
    return len(text)


def _break_at(text: str, budget: int) -> tuple[int, bool]:
    """Cut index for ``text`` within ``budget``; ``True`` when it lands on a boundary."""
    hard = _prefix_within(text, budget)
    if hard >= len(text):
        return len(text), True
    floor = hard // 2
    for mark in _BREAKS:
        kept = len(mark.rstrip())
        at = text.rfind(mark, floor, hard - kept + len(mark))
        if at > 0:
            return at + kept, True
    return hard, False


class PlainTextSplitter:
    """Cut plain text into Telegram-sized parts before it is escaped."""

    def split(self, text: str, limit: int, *, first_limit: int | None = None) -> list[str]:
        parts: list[str] = []
        rest = (text or "").strip()
        budget = first_limit or limit
        while rest:
            if telegram_length(rest) <= budget:
                parts.append(rest)
                break
            cut, _ = _break_at(rest, budget)
            cut = max(cut, 1)
            head, rest = self._balance_fence(rest[:cut].rstrip(), rest[cut:].lstrip())
            if head:
                parts.append(head)
            budget = limit
        return parts

    def fit(self, text: str, limit: int) -> str:
        """One part within ``limit``; an ellipsis marks a cut."""
        if telegram_length(text or "") <= limit:
            return text or ""
        if limit <= telegram_length(ELLIPSIS):
            return ""
        parts = self.split(text, limit - telegram_length(ELLIPSIS))
        return parts[0] + ELLIPSIS if parts else ""

    @staticmethod
    def _balance_fence(head: str, rest: str) -> tuple[str, str]:
        """A cut inside a ``` fence closes it here and reopens it in the next part."""
        fences = list(_FENCE.finditer(head))
        if len(fences) % 2 == 0:
            return head, rest
        language = fences[-1].group(1)
        return f"{head}\n```", f"```{language}\n{rest}"


@dataclass(slots=True)
class _HtmlPart:
    """One HTML part under construction. Tags are ``(name, raw start tag)`` pairs."""

    pieces: list[str] = field(default_factory=list)
    used: int = 0

    @classmethod
    def reopening(cls, opened: list[tuple[str, str]]) -> _HtmlPart:
        return cls(pieces=[raw for _, raw in opened])

    def render(self, opened: list[tuple[str, str]], suffix: str = "") -> str:
        closers = "".join(f"</{name}>" for name, _ in reversed(opened))
        return "".join(self.pieces).rstrip() + suffix + closers


class HtmlSplitter:
    """Split trusted Telegram HTML by visible length without breaking tags."""

    def visible_length(self, markup: str) -> int:
        return telegram_length(html.unescape(_TAG.sub("", markup or "")))

    def split(self, markup: str, limit: int, *, first_limit: int | None = None) -> list[str]:
        return self._split(markup, limit, first_limit=first_limit)

    def fit(self, markup: str, limit: int) -> str:
        """One part within ``limit``; an ellipsis inside the open tags marks a cut."""
        if self.visible_length(markup) <= limit:
            return markup or ""
        if limit <= telegram_length(ELLIPSIS):
            return ""
        parts = self._split(markup, limit - telegram_length(ELLIPSIS), first_suffix=ELLIPSIS)
        return parts[0] if parts else ""

    def _split(
        self,
        markup: str,
        limit: int,
        *,
        first_limit: int | None = None,
        first_suffix: str = "",
    ) -> list[str]:
        parts: list[str] = []
        opened: list[tuple[str, str]] = []
        current = _HtmlPart()
        budget = first_limit or limit

        def flush() -> None:
            nonlocal current, budget
            parts.append(current.render(opened, first_suffix if not parts else ""))
            current = _HtmlPart.reopening(opened)
            budget = limit

        for closing, name, raw in self._tokens(markup or ""):
            if name:
                if closing:
                    self._close(opened, name)
                else:
                    opened.append((name, raw))
                current.pieces.append(raw)
                continue
            visible = html.unescape(raw)
            untouched = True
            while visible:
                if current.used == 0 and parts:
                    stripped = visible.lstrip()
                    untouched = untouched and stripped == visible
                    visible = stripped
                    if not visible:
                        break
                size = telegram_length(visible)
                room = budget - current.used
                if size <= room:
                    current.pieces.append(raw if untouched else html.escape(visible, quote=False))
                    current.used += size
                    break
                cut, soft = _break_at(visible, room) if room > 0 else (0, False)
                if current.used > 0 and (not soft or cut == 0):
                    flush()
                    continue
                cut = max(cut, 1)
                head = visible[:cut].rstrip()
                current.pieces.append(html.escape(head, quote=False))
                current.used += telegram_length(head)
                visible = visible[cut:]
                untouched = False
                flush()
        if current.used > 0 or not parts:
            parts.append(current.render(opened, first_suffix if not parts else ""))
        return parts

    @staticmethod
    def _tokens(markup: str) -> Iterator[tuple[bool, str, str]]:
        """Yield ``(closing, tag name, raw)`` for tags and ``(False, "", raw)`` for text."""
        position = 0
        for match in _TAG.finditer(markup):
            if match.start() > position:
                yield False, "", markup[position : match.start()]
            yield match.group(1) == "/", match.group(2).lower(), match.group(0)
            position = match.end()
        if position < len(markup):
            yield False, "", markup[position:]

    @staticmethod
    def _close(opened: list[tuple[str, str]], name: str) -> None:
        for index in range(len(opened) - 1, -1, -1):
            if opened[index][0] == name:
                del opened[index]
                return
