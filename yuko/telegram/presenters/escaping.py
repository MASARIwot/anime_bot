"""HTML escaping and light Markdown → Telegram HTML for chat replies.

Outbound chat uses ParseMode.HTML (bot default). Trusted screens set
``already_html=True`` and pass markup they built themselves. Model / plain
text goes through ``prepared_text(..., already_html=False)``, which:

1. Normalizes entities (``html.unescape``)
2. Keeps Telegram-safe HTML the model already emitted (``<i>…</i>``, …)
3. Turns remaining bare ``http(s)`` URLs into ``<a href>`` anchors
4. Escapes everything else (``<`` ``>`` ``&``)
5. Converts common Markdown (``**bold**``, links, …) to Telegram HTML

Telegram HTML parse mode does not autolink bare URLs (unlike plain text
or rich messages). Anchors keep a long source URL clickable even when the
client wraps it across lines.

So users never see literal ``**asterisks**`` or literal ``<i>tags</i>``.

Emitted tags follow Telegram Bot API HTML style
(https://core.telegram.org/bots/api#formatting-options).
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
# Bare URLs in café replies. Stop at whitespace, quotes, angle brackets, or a stash mark.
_BARE_URL = re.compile(r"https?://[^\s<>\"'`\x00]+", re.I)
_URL_TRAIL_PUNCT = ".,;:!?\"'"
_URL_CLOSE_OPEN = {")": "(", "]": "[", "}": "{", ">": "<"}

# Innermost Telegram-safe paired tags the model may already emit.
_SAFE_PAIR = re.compile(
    r"<(b|strong|i|em|u|ins|s|strike|del|code|tg-spoiler)>([^<]*)</\1>"
    r"|<span\s+class=[\"']tg-spoiler[\"']>([^<]*)</span>"
    r"|<a\s+href=[\"'](https?://[^\"']+|tg://user\?id=\d+)[\"']>([^<]*)</a>",
    re.I,
)
_TAG_ALIAS = {
    "strong": "b",
    "em": "i",
    "ins": "u",
    "strike": "s",
    "del": "s",
}


def escape_html(text: str) -> str:
    return html.escape(text or "", quote=False)


def escape_dynamic(text: str) -> str:
    """Escape a value that will be placed inside trusted HTML."""
    return escape_html(text)


def prepared_text(text: str, *, already_html: bool, autolink: bool = True) -> str:
    if already_html:
        return text
    return markdownish_to_telegram_html(text, autolink=autolink)


def markdownish_to_telegram_html(text: str, *, autolink: bool = True) -> str:
    """Escape plain text and convert common LLM Markdown / safe HTML to Telegram HTML."""
    if not text:
        return ""

    # Normalize so "&lt;i&gt;x&lt;/i&gt;" and "<i>x</i>" are handled the same.
    text = html.unescape(text)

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
            label = _format_label(match.group(1))
            href = html.escape(match.group(2), quote=True)
            return stash(f'<a href="{href}">{label}</a>')

        return _LINK.sub(repl, value)

    def take_existing_html(value: str) -> str:
        """Keep Telegram-allow-listed tags the model already wrote; escape their bodies."""

        def repl(match: re.Match[str]) -> str:
            if match.group(1):
                tag = _TAG_ALIAS.get(match.group(1).lower(), match.group(1).lower())
                inner = escape_html(match.group(2))
                inner = _apply_inline_markup(inner)
                return stash(f"<{tag}>{inner}</{tag}>")
            raw = match.group(0)
            lower = raw.lower()
            if lower.startswith("<span"):
                inner = escape_html(match.group(3) or "")
                inner = _apply_inline_markup(inner)
                return stash(f"<tg-spoiler>{inner}</tg-spoiler>")
            href = html.escape(match.group(4) or "", quote=True)
            inner = escape_html(match.group(5) or "")
            inner = _apply_inline_markup(inner)
            return stash(f'<a href="{href}">{inner}</a>')

        previous = None
        while previous != value:
            previous = value
            value = _SAFE_PAIR.sub(repl, value)
        return value

    def take_bare_urls(value: str) -> str:
        """Turn leftover http(s) URLs into Telegram anchors.

        HTML parse mode does not emit ``messageEntityUrl`` for bare text, so a
        café source list would otherwise stay unclickable. Stashing the anchor
        also keeps ``_`` inside a URL from being read as Markdown italic.
        """

        def repl(match: re.Match[str]) -> str:
            url, trail = _split_url_and_trail(match.group(0))
            if not _looks_like_http_url(url):
                return match.group(0)
            href = html.escape(url, quote=True)
            label = escape_html(url)
            return stash(f'<a href="{href}">{label}</a>') + trail

        return _BARE_URL.sub(repl, value)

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
    working = take_existing_html(working)
    if autolink:
        working = take_bare_urls(working)

    def take_blockquotes(value: str) -> str:
        def repl(match: re.Match[str]) -> str:
            inner = strip_quote_prefix(match.group(1))
            body = escape_html(inner)
            body = _apply_inline_markup(body)
            body = _resolve(body, spots)
            return stash(f"<blockquote>{body}</blockquote>")

        return _BLOCKQUOTE.sub(repl, value)

    working = take_blockquotes(working)
    working = escape_html(working)
    working = _apply_inline_markup(working)
    return _resolve(working, spots)


def _looks_like_http_url(url: str) -> bool:
    lowered = url.lower()
    return lowered.startswith("https://") or lowered.startswith("http://")


def _split_url_and_trail(raw: str) -> tuple[str, str]:
    """Keep sentence punctuation and unmatched closers out of the href."""
    url = raw
    trail: list[str] = []
    while url:
        last = url[-1]
        if last in _URL_TRAIL_PUNCT:
            trail.append(last)
            url = url[:-1]
            continue
        opener = _URL_CLOSE_OPEN.get(last)
        if opener is not None and url.count(opener) < url.count(last):
            trail.append(last)
            url = url[:-1]
            continue
        break
    return url, "".join(reversed(trail))


def _format_label(label: str) -> str:
    """Escape a Markdown link label and convert inner ``**bold**`` / ``*italic*``."""
    body = escape_html(label)
    return _apply_inline_markup(body)


def _resolve(value: str, spots: list[str]) -> str:
    """Replace placeholders; repeat so nested stashes expand fully."""
    previous = None
    while previous != value:
        previous = value
        value = _PLACEHOLDER.sub(lambda m: spots[int(m.group(1))], value)
    return value


def _wrap_tag(tag: str, inner: str) -> str:
    """Wrap text in ``tag``, splitting around placeholders so ``code``/``pre``
    stay siblings — never nested inside b/i/s/spoiler.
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
        return _wrap_tag("b", _wrap_tag("i", match.group(1)))

    working = _BOLD_ITALIC.sub(bold_italic, working)
    working = _BOLD.sub(lambda m: _wrap_tag("b", m.group(1) or m.group(2)), working)
    working = _ITALIC.sub(lambda m: _wrap_tag("i", m.group(1) or m.group(2)), working)
    working = _STRIKE.sub(lambda m: _wrap_tag("s", m.group(1)), working)
    working = _SPOILER.sub(lambda m: _wrap_tag("tg-spoiler", m.group(1)), working)
    return working
