"""HTML escaping and light Markdown → Telegram HTML for chat replies.

Outbound chat uses ParseMode.HTML (bot default). Trusted screens set
``already_html=True`` and pass markup they built themselves. Model / plain
text goes through ``prepared_text(..., already_html=False)``, which escapes
untrusted content and converts common LLM Markdown to Telegram HTML so users
do not see literal ``**asterisks**``.

Emitted tags follow Telegram Bot API HTML style
(https://core.telegram.org/bots/api#formatting-options): ``b``, ``i``, ``s``,
``tg-spoiler``, ``a``, ``code``, ``pre`` (with optional nested
``code class="language-…"``), and ``blockquote``. Literal ``<``, ``>``, ``&``
outside tags are escaped as ``&lt;``, ``&gt;``, ``&amp;``. Nesting keeps
``code``/``pre`` as siblings of bold/italic/strike/spoiler (Telegram forbids
those pairs containing each other).
"""

from __future__ import annotations

import html
import re

_CODE_FENCE = re.compile(r"```([\w+-]*)\r?\n?([\s\S]*?)```")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+|tg://user\?id=\d+)\)")
_SPOILER = re.compile(r"\|\|(?!\s)(.+?)(?<!\s)\|\|")
_BOLD_ITALIC = re.compile(r"\*\*\*(?!\s)(.+?)(?<!\s)\*\*\*")
_BOLD = re.compile(r"\*\*(?!\s)(.+?)(?<!\s)\*\*|__(?!\s)(.+?)(?<!\s)__")
_ITALIC = re.compile(
    r"(?<!\*)\*(?!\s|\*)(.+?)(?<!\s|\*)\*(?!\*)"
    r"|(?<!\w)_(?!\s|_)(.+?)(?<!\s|_)_(?!\w)"
)
_STRIKE = re.compile(r"~~(?!\s)(.+?)(?<!\s)~~")
_BLOCKQUOTE = re.compile(r"(?m)^(>(?: .*)?(?:\n>(?: .*)?)*)$")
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
            lang = (match.group(1) or "").strip()
            body = escape_html(match.group(2).strip("\n"))
            if lang:
                safe_lang = escape_html(lang)
                return stash(
                    f'<pre><code class="language-{safe_lang}">{body}</code></pre>'
                )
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

    def strip_quote_prefix(block: str) -> str:
        lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("> "):
                lines.append(line[2:])
            elif line == ">":
                lines.append("")
            else:
                lines.append(line.lstrip(">"))
        return "\n".join(lines)

    working = take_fences(text)
    working = take_inline_code(working)
    working = take_links(working)

    # Blockquotes before escaping so leading ">" is not turned into &gt;.
    def take_blockquotes(value: str) -> str:
        def repl(match: re.Match[str]) -> str:
            inner = strip_quote_prefix(match.group(1))
            # Escape + inline markup on the quote body, then stash the finished
            # HTML so later restores do not leave nested placeholders.
            body = escape_html(inner)
            body = _apply_inline_markup(body)
            body = _resolve(body, spots)
            return stash(f"<blockquote>{body}</blockquote>")

        return _BLOCKQUOTE.sub(repl, value)

    working = take_blockquotes(working)
    working = escape_html(working)
    working = _apply_inline_markup(working)
    return _resolve(working, spots)


def _resolve(value: str, spots: list[str]) -> str:
    """Replace placeholders; repeat so nested stashes expand fully."""
    previous = None
    while previous != value:
        previous = value
        value = _PLACEHOLDER.sub(lambda m: spots[int(m.group(1))], value)
    return value


def _wrap_tag(tag: str, inner: str) -> str:
    """Wrap text in ``tag``, splitting around placeholders so ``code``/``pre``
    (and other stashed HTML) stay siblings — never nested inside b/i/s/spoiler.
    """
    if not inner:
        return ""
    if not _PLACEHOLDER.search(inner):
        return f"<{tag}>{inner}</{tag}>"

    out: list[str] = []
    idx = 0
    for match in _PLACEHOLDER.finditer(inner):
        before = inner[idx : match.start()]
        if before:
            out.append(f"<{tag}>{before}</{tag}>")
        out.append(match.group(0))
        idx = match.end()
    after = inner[idx:]
    if after:
        out.append(f"<{tag}>{after}</{tag}>")
    return "".join(out)


def _apply_inline_markup(working: str) -> str:
    """Apply spoiler/bold/italic/strike after HTML escape of plain segments."""

    def bold_italic(match: re.Match[str]) -> str:
        # ***text*** → <b><i>text</i></b> (properly nested, never crossed).
        return _wrap_tag("b", _wrap_tag("i", match.group(1)))

    working = _BOLD_ITALIC.sub(bold_italic, working)
    working = _BOLD.sub(lambda m: _wrap_tag("b", m.group(1) or m.group(2)), working)
    working = _ITALIC.sub(lambda m: _wrap_tag("i", m.group(1) or m.group(2)), working)
    working = _STRIKE.sub(lambda m: _wrap_tag("s", m.group(1)), working)
    working = _SPOILER.sub(lambda m: _wrap_tag("tg-spoiler", m.group(1)), working)
    return working
