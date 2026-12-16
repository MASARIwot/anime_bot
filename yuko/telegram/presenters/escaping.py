"""HTML escaping and light Markdown → Telegram HTML for chat replies.

Outbound chat uses ParseMode.HTML (bot default). Trusted screens set
``already_html=True`` and pass markup they built themselves. Model / plain
text goes through ``prepared_text(..., already_html=False)``, which escapes
untrusted content and converts common LLM Markdown to Telegram HTML so users
do not see literal ``**asterisks**``.
"""

from __future__ import annotations

import html
import re

_CODE_FENCE = re.compile(r"```([\w+-]*)\r?\n?([\s\S]*?)```")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_BOLD = re.compile(r"\*\*(?!\s)(.+?)(?<!\s)\*\*|__(?!\s)(.+?)(?<!\s)__")
_ITALIC = re.compile(
    r"(?<!\*)\*(?!\s|\*)(.+?)(?<!\s|\*)\*(?!\*)"
    r"|(?<!\w)_(?!\s|_)(.+?)(?<!\s|_)_(?!\w)"
)
_STRIKE = re.compile(r"~~(?!\s)(.+?)(?<!\s)~~")
_PLACEHOLDER = re.compile(r"\x00(\d+)\x00")


def escape_html(text: str) -> str:
    return html.escape(text or "", quote=False)


def escape_dynamic(text: str) -> str:
    """Escape a value that will be placed inside trusted HTML."""
    return escape_html(text)


def prepared_text(text: str, *, already_html: bool) -> str:
    if already_html:
        return text
    return markdownish_to_telegram_html(text)


def markdownish_to_telegram_html(text: str) -> str:
    """Escape plain text and convert common LLM Markdown to Telegram HTML."""
    if not text:
        return ""

    spots: list[str] = []

    def stash(fragment: str) -> str:
        spots.append(fragment)
        return f"\x00{len(spots) - 1}\x00"

    def take_fences(value: str) -> str:
        def repl(match: re.Match[str]) -> str:
            body = escape_html(match.group(2).strip("\n"))
            return stash(f"<pre>{body}</pre>")

        return _CODE_FENCE.sub(repl, value)

    def take_inline_code(value: str) -> str:
        def repl(match: re.Match[str]) -> str:
            return stash(f"<code>{escape_html(match.group(1))}</code>")

        return _INLINE_CODE.sub(repl, value)

    def take_links(value: str) -> str:
        def repl(match: re.Match[str]) -> str:
            label = escape_html(match.group(1))
            href = html.escape(match.group(2), quote=True)
            return stash(f'<a href="{href}">{label}</a>')

        return _LINK.sub(repl, value)

    working = take_fences(text)
    working = take_inline_code(working)
    working = take_links(working)
    # Escape remaining plain text; Markdown markers (*, _, ~) survive.
    working = escape_html(working)

    working = _BOLD.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", working)
    working = _ITALIC.sub(lambda m: f"<i>{m.group(1) or m.group(2)}</i>", working)
    working = _STRIKE.sub(lambda m: f"<s>{m.group(1)}</s>", working)

    return _PLACEHOLDER.sub(lambda m: spots[int(m.group(1))], working)
