"""Outbound text: escape untrusted content and convert LLM Markdown to HTML."""

from __future__ import annotations

from yuko.telegram.presenters.escaping import (
    escape_html,
    markdownish_to_telegram_html,
    prepared_text,
)


def test_prepared_text_passes_trusted_html_through() -> None:
    assert prepared_text("<b>Меню</b>", already_html=True) == "<b>Меню</b>"


def test_prepared_text_escapes_raw_tags_and_ampersands() -> None:
    assert prepared_text("<script>", already_html=False) == "&lt;script&gt;"
    assert (
        prepared_text("<b>не html</b> & ще", already_html=False)
        == "&lt;b&gt;не html&lt;/b&gt; &amp; ще"
    )
    assert escape_html("<b>hi</b> & you") == "&lt;b&gt;hi&lt;/b&gt; &amp; you"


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


def test_fenced_code_and_strike() -> None:
    raw = "Було ~~було~~:\n```\n<a>\n```"
    out = markdownish_to_telegram_html(raw)
    assert "<s>було</s>" in out
    assert "<pre>&lt;a&gt;</pre>" in out


def test_underscore_bold_and_word_safe_italic() -> None:
    assert prepared_text("title __Frieren__ ok", already_html=False) == (
        "title <b>Frieren</b> ok"
    )
    # snake_case must not become italic
    assert prepared_text("mal_id лишається", already_html=False) == "mal_id лишається"
