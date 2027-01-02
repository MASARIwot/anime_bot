from __future__ import annotations

from yuko.integrations.mikai import (
    format_latest_releases_reply,
    format_ukrainian_releases_reply,
    looks_like_release_list_html,
    mikai_urls_in,
)
from yuko.telegram.presenters.escaping import prepared_text
from yuko.telegram.presenters.send import reply_parts
from yuko.telegram.presenters.rich import blocks_for
from yuko.domain.view import RichDocument, RichSection


def _rows() -> list[dict]:
    return [
        {
            "title": "Військова історія <маленької> дівчинки & сезон 2",
            "title_ukrainian": "Військова історія <маленької> дівчинки & сезон 2",
            "title_english": "Saga & <Two>",
            "kind": "dub",
            "episode": 9,
            "added_at": "2026-12-14T22:46:30Z",
            "url": "https://mikai.me/anime/7456-viiskova-istoriia-malenkoi-divchynky-s-2",
            "telegram_url": "https://t.me/melvoice/4193",
        },
        {
            "title": "Перекури за супермаркетом",
            "title_ukrainian": "Перекури за супермаркетом",
            "title_english": "Smoking Behind the Supermarket",
            "kind": "subtitles",
            "episode": 12,
            "added_at": "2026-11-07T12:00:00Z",
            "url": "https://mikai.me/anime/12-other-title",
            "team": "Other Team",
        },
    ]


def test_ukrainian_release_list_uses_linked_titles_and_no_raw_urls() -> None:
    reply = format_latest_releases_reply(_rows(), "uk")
    assert reply.startswith("<b>Останні релізи Melodic Voice</b>\n\n")
    assert (
        '<a href="https://mikai.me/anime/7456-viiskova-istoriia-malenkoi-divchynky-s-2">'
        "Військова історія &lt;маленької&gt; дівчинки &amp; сезон 2</a>"
    ) in reply
    assert "🎙 9 серій · 14 грудня · " in reply
    older = format_latest_releases_reply(
        [{**_rows()[0], "added_at": "2025-12-01T21:28:48Z", "telegram_url": ""}],
        "uk",
    )
    assert "1 грудня 2025" in older
    assert '<a href="https://t.me/melvoice/4193">Дивитися в Telegram</a>' in reply
    assert "💬 12 серій · субтитри · 7 листопада" in reply
    assert "🎙 ·" not in reply
    assert "💬 ·" not in reply
    assert "\n\n<a href=" in reply
    assert reply.endswith("<i>Дані: mikai.me</i>")
    assert "\nhttps://" not in reply
    assert looks_like_release_list_html(reply)
    assert mikai_urls_in(reply) == [
        "https://mikai.me/anime/7456-viiskova-istoriia-malenkoi-divchynky-s-2",
        "https://mikai.me/anime/12-other-title",
    ]


def test_english_release_list_and_ukrainian_dub_team() -> None:
    english = format_latest_releases_reply(_rows(), "en")
    assert english.startswith("<b>Latest Melodic Voice releases</b>")
    assert "Saga &amp; &lt;Two&gt;" in english
    assert "episode 9 · 14 December" in english
    assert "Watch in Telegram" in english
    assert "episode 12 · subtitles · 7 November" in english
    assert english.endswith("<i>Data: mikai.me</i>")

    dubs = format_ukrainian_releases_reply(_rows(), "uk")
    assert dubs.startswith("<b>Останні релізи української озвучки</b>")
    assert "Other Team" in dubs
    assert "\nhttps://" not in dubs


def test_release_list_renders_on_relay_caption_and_split_paths() -> None:
    reply = format_latest_releases_reply(_rows(), "uk")
    relayed = prepared_text(reply, already_html=False)
    assert "<b>Останні релізи Melodic Voice</b>" in relayed
    assert "&lt;b&gt;" not in relayed
    assert 'href="https://t.me/melvoice/4193"' in relayed
    assert "\nhttps://" not in relayed

    caption = reply_parts(reply, html=True, private=True, caption=True)
    assert caption
    assert all("<a href=" in part or "mikai.me" in part for part in caption[:1])
    assert all("&lt;a " not in part and "**" not in part for part in caption)

    long_rows = []
    for index in range(40):
        row = dict(_rows()[0])
        row["title"] = f"Довгий тайтл {index} " + ("назва " * 12)
        row["title_ukrainian"] = row["title"]
        row["url"] = f"https://mikai.me/anime/{index}-long-title"
        long_rows.append(row)
    parts = reply_parts(
        format_latest_releases_reply(long_rows, "uk"),
        html=True,
        private=True,
        caption=False,
    )
    assert len(parts) > 1
    for part in parts:
        assert part.count("<a ") == part.count("</a>")
        assert part.count("<b>") == part.count("</b>")
        assert "&lt;a " not in part
        assert "\nhttps://" not in part


def test_news_rich_release_rows_use_links_not_raw_urls() -> None:
    from aiogram.types import RichTextUrl

    document = RichDocument(
        kind="anime",
        title="Аніме цього сезону",
        sections=(
            RichSection(
                heading="Останні релізи Melodic Voice",
                releases=(
                    (
                        "Перекури за супермаркетом",
                        "https://mikai.me/anime/12-other-title",
                        "💬 12 серій · субтитри · 7 листопада",
                        "Дивитися в Telegram",
                        "https://t.me/melvoice/4193",
                        "Дивитися відео",
                        "https://peertube.in.ua/videos/watch/4a8cdc3b-6901-4881-a482-46acfc600291",
                    ),
                    (
                        "СІТІ: Анімація",
                        "https://mikai.me/anime/3057-siti-animatsiia",
                        "🎙 12 серій · 1 грудня 2025",
                        "Дивитися в Telegram",
                        "https://t.me/melvoice/3970",
                        "",
                        "",
                    ),
                ),
            ),
        ),
        footer="Дані: mikai.me",
    )
    blocks = blocks_for(document)
    texts = []
    for block in blocks:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            texts.append(text)
        elif isinstance(text, RichTextUrl):
            texts.append(text.text)
            assert text.url.startswith("https://")
        elif isinstance(text, list):
            for part in text:
                if isinstance(part, str):
                    texts.append(part)
                else:
                    texts.append(part.text)
                    assert part.url.startswith("https://")
    joined = "\n".join(texts)
    assert "Перекури за супермаркетом" in joined
    assert "Дивитися в Telegram" in joined
    assert "Дивитися відео" in joined
    assert "СІТІ: Анімація" in joined
    assert "https://" not in joined
    assert "<a " not in joined
    assert any(getattr(block, "text", None) == " " for block in blocks)
    assert joined.index("Перекури за супермаркетом") < joined.index("СІТІ: Анімація")
