"""Outbound text: escape untrusted content and convert LLM Markdown to HTML.

Aligned with Telegram Bot API HTML style:
https://core.telegram.org/bots/api#formatting-options
"""

from __future__ import annotations

import re

from yuko.telegram.presenters.escaping import (
    escape_html,
    markdownish_to_telegram_html,
    prepared_text,
)

# Tags we emit from Markdown conversion (subset of Telegram HTML allow-list).
_EMITTED_TAG = re.compile(
    r"</?(?:b|i|s|a|code|pre|blockquote|tg-spoiler)(?:\s[^>]*)?>",
    re.I,
)


def test_prepared_text_passes_trusted_html_through() -> None:
    assert prepared_text("<b>Меню</b>", already_html=True) == "<b>Меню</b>"


def test_prepared_text_escapes_raw_tags_and_ampersands() -> None:
    """Docs: <, >, & outside tags → &lt; &gt; &amp;."""
    assert prepared_text("<script>", already_html=False) == "&lt;script&gt;"
    assert (
        prepared_text("<b>не html</b> & ще", already_html=False)
        == "&lt;b&gt;не html&lt;/b&gt; &amp; ще"
    )
    assert escape_html("<b>hi</b> & you") == "&lt;b&gt;hi&lt;/b&gt; &amp; you"
    assert '"' in prepared_text('скажи "привіт"', already_html=False)


def test_ua_bold_title_becomes_telegram_html() -> None:
    """User-visible Frieren example: LLM **bold** must not stay as asterisks."""
    raw = "Рекомендую **Sousou no Frieren** — спокійне фентезі."
    assert prepared_text(raw, already_html=False) == (
        "Рекомендую <b>Sousou no Frieren</b> — спокійне фентезі."
    )


def test_ua_italic_and_code() -> None:
    raw = "Це *дуже* цікаве аніме; код серії `FRIEREN`."
    assert prepared_text(raw, already_html=False) == (
        "Це <i>дуже</i> цікаве аніме; код серії <code>FRIEREN</code>."
    )


def test_markdown_link_escapes_href_and_label() -> None:
    raw = "Дивись [трейлер <b>](https://example.com/a?x=1&y=2)"
    assert prepared_text(raw, already_html=False) == (
        'Дивись <a href="https://example.com/a?x=1&amp;y=2">трейлер &lt;b&gt;</a>'
    )


def test_code_span_keeps_inner_markdown_literal() -> None:
    raw = "Не чіпай `**не жирний**` у коді."
    assert prepared_text(raw, already_html=False) == (
        "Не чіпай <code>**не жирний**</code> у коді."
    )


def test_fenced_code_language_and_strike() -> None:
    """Docs: language via nested <pre><code class=\"language-…\">."""
    raw = "Було ~~було~~:\n```python\n<a>\n```"
    out = markdownish_to_telegram_html(raw)
    assert "<s>було</s>" in out
    assert '<pre><code class="language-python">&lt;a&gt;</code></pre>' in out


def test_underscore_bold_and_word_safe_italic() -> None:
    assert prepared_text("title __Frieren__ ok", already_html=False) == (
        "title <b>Frieren</b> ok"
    )
    # snake_case must not become italic (LLM GFM; __ is bold, not MDV2 underline)
    assert prepared_text("mal_id лишається", already_html=False) == "mal_id лишається"


def test_triple_star_nests_bold_italic_without_crossing() -> None:
    """Regression: #22 emitted <b><i>…</b></i> which violates Telegram nesting."""
    out = prepared_text("***Sousou no Frieren***", already_html=False)
    assert out == "<b><i>Sousou no Frieren</i></b>"
    assert "</b></i>" not in out
    assert "</i></b>" in out


def test_nested_inline_markup_stays_well_formed() -> None:
    assert prepared_text("**bold *italic* still**", already_html=False) == (
        "<b>bold <i>italic</i> still</b>"
    )
    assert prepared_text("*italic **bold** still*", already_html=False) == (
        "<i>italic <b>bold</b> still</i>"
    )


def test_code_inside_bold_becomes_siblings() -> None:
    """Docs: bold/italic/strike/spoiler must not contain code/pre."""
    out = prepared_text("**nested `code` bad**", already_html=False)
    assert out == "<b>nested </b><code>code</code><b> bad</b>"
    assert "<b>nested <code>" not in out


def test_spoiler_and_blockquote() -> None:
    assert prepared_text("секрет ||спойлер|| тут", already_html=False) == (
        "секрет <tg-spoiler>спойлер</tg-spoiler> тут"
    )
    assert prepared_text("> перший рядок\n> **жирний**", already_html=False) == (
        "<blockquote>перший рядок\n<b>жирний</b></blockquote>"
    )


def test_ampersand_inside_bold() -> None:
    assert prepared_text("A & B **C < D**", already_html=False) == (
        "A &amp; B <b>C &lt; D</b>"
    )


def test_emitted_tags_are_telegram_html_allowlist() -> None:
    sample = prepared_text(
        "***x*** **y** *z* ~~s~~ ||p|| `c` ```py\n1\n``` [a](https://t.me/)\n> q",
        already_html=False,
    )
    assert "<blockquote>q</blockquote>" in sample
    assert '<pre><code class="language-py">1</code></pre>' in sample
    # After removing allow-listed tags, no raw angle-bracket tags remain.
    stripped = _EMITTED_TAG.sub("", sample)
    assert "<" not in stripped
