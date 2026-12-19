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


def test_prepared_text_escapes_unsafe_tags_and_ampersands() -> None:
    """Docs: <, >, & outside tags → &lt; &gt; &amp;. Unsafe tags stay escaped."""
    assert prepared_text("<script>", already_html=False) == "&lt;script&gt;"
    assert escape_html("<b>hi</b> & you") == "&lt;b&gt;hi&lt;/b&gt; &amp; you"
    assert prepared_text("A & B", already_html=False) == "A &amp; B"
    assert '"' in prepared_text('скажи "привіт"', already_html=False)


def test_llm_html_italic_not_double_escaped() -> None:
    """Café bug: model emitted <i>Immoral Guild</i>; escaping made tags literal."""
    raw = "Спробуй <i>Immoral Guild</i> — легкий екшен."
    assert prepared_text(raw, already_html=False) == (
        "Спробуй <i>Immoral Guild</i> — легкий екшен."
    )
    # Entity-encoded form from a confused model must also become real tags.
    assert prepared_text("Дивись &lt;i&gt;Immoral Guild&lt;/i&gt;", already_html=False) == (
        "Дивись <i>Immoral Guild</i>"
    )
    assert prepared_text("<b>не html</b> & ще", already_html=False) == (
        "<b>не html</b> &amp; ще"
    )
    assert prepared_text("<em>DxD</em> і <strong>ого</strong>", already_html=False) == (
        "<i>DxD</i> і <b>ого</b>"
    )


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


def test_markdown_bold_inside_link_label() -> None:
    assert prepared_text("[**DxD**](https://example.com/)", already_html=False) == (
        '<a href="https://example.com/"><b>DxD</b></a>'
    )


_FRIEREN_WIKI = "https://en.wikipedia.org/wiki/Frieren"
_FRIEREN_MAL = "https://myanimelist.net/anime/52991/Sousou_no_Frieren"
_FRIEREN_MANGADEX = (
    "https://mangadex.org/title/b0b721ff-c388-4486-aa0f-c2b0bb321512/"
    "sousou-no-frieren?order=asc"
)


def test_ua_frieren_source_bullets_become_telegram_anchors() -> None:
    """HTML parse mode does not autolink bare URLs; café source lists must."""
    raw = (
        "Джерела про **Sousou no Frieren**:\n"
        f"- {_FRIEREN_WIKI}\n"
        f"- {_FRIEREN_MAL}\n"
        f"- {_FRIEREN_MANGADEX}"
    )
    out = prepared_text(raw, already_html=False)
    assert "<b>Sousou no Frieren</b>" in out
    for url in (_FRIEREN_WIKI, _FRIEREN_MAL, _FRIEREN_MANGADEX):
        assert f'<a href="{url}">{url}</a>' in out
        assert f"- {url}" not in out
    # The long MangaDex URL stays one href, so a visual wrap cannot split it.
    mangadex_anchor = f'<a href="{_FRIEREN_MANGADEX}">{_FRIEREN_MANGADEX}</a>'
    assert mangadex_anchor in out
    assert "\n" not in mangadex_anchor


def test_bare_url_query_ampersand_is_escaped_in_href_and_label() -> None:
    raw = "Дивись https://example.com/a?x=1&y=2 будь ласка."
    assert prepared_text(raw, already_html=False) == (
        'Дивись <a href="https://example.com/a?x=1&amp;y=2">'
        "https://example.com/a?x=1&amp;y=2</a> будь ласка."
    )


def test_bare_url_keeps_trailing_sentence_punct_outside_anchor() -> None:
    raw = f"Читай {_FRIEREN_WIKI}."
    assert prepared_text(raw, already_html=False) == (
        f'Читай <a href="{_FRIEREN_WIKI}">{_FRIEREN_WIKI}</a>.'
    )


def test_underscore_inside_bare_url_is_not_italic() -> None:
    raw = "https://example.com/foo_bar_baz"
    assert prepared_text(raw, already_html=False) == (
        '<a href="https://example.com/foo_bar_baz">https://example.com/foo_bar_baz</a>'
    )


def test_url_inside_code_and_markdown_link_stay_single_anchors() -> None:
    assert prepared_text(f"`{_FRIEREN_WIKI}`", already_html=False) == (
        f"<code>{_FRIEREN_WIKI}</code>"
    )
    assert prepared_text(f"[MAL]({_FRIEREN_MAL})", already_html=False) == (
        f'<a href="{_FRIEREN_MAL}">MAL</a>'
    )
    already = f'<a href="{_FRIEREN_WIKI}">Вікі</a>'
    assert prepared_text(already, already_html=False) == already


def test_autolink_can_stay_off_for_photo_captions() -> None:
    """Poster captions keep the previous plain trailer URL."""
    trailer = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert prepared_text(trailer, already_html=False, autolink=False) == trailer


def test_wikipedia_url_keeps_balanced_parentheses() -> None:
    url = "https://en.wikipedia.org/wiki/Frieren_(character)"
    assert prepared_text(f"({url})", already_html=False) == (
        f'(<a href="{url}">{url}</a>)'
    )
