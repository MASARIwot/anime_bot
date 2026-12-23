"""Long replies and captions fit Telegram limits without broken HTML (issue #121)."""

from __future__ import annotations

import re
from datetime import datetime
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest
from aiogram.types import Chat, Message, User

from yuko.agents.research import ResearchReport
from yuko.domain.text_limits import (
    CAPTION_LIMIT,
    ELLIPSIS,
    MESSAGE_LIMIT,
    HtmlSplitter,
    PlainTextSplitter,
    telegram_length,
)
from yuko.domain.turn import OutgoingMessage, TurnResult
from yuko.domain.view import Button, CallbackOutcome, Screen
from yuko.services.stickers import StickerCatalog, StickerCooldown
from yuko.services.watch import REPORT_LIMIT, format_report
from yuko.telegram.presenters import callback_delivery as delivery
from yuko.telegram.presenters.send import _send_poster, reply_parts, send_turn_result
from yuko.telegram.presenters.text_layout import TEXT_LAYOUT

_BROKEN_ENTITY = re.compile(r"&(?!amp;|lt;|gt;|quot;|#\d+;)")
_HTML = HtmlSplitter()


class _TagBalance(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.ok = True

    def handle_starttag(self, tag, attrs) -> None:
        self.stack.append(tag)

    def handle_endtag(self, tag) -> None:
        if not self.stack or self.stack.pop() != tag:
            self.ok = False


def assert_telegram_html(part: str, limit: int) -> None:
    checker = _TagBalance()
    checker.feed(part)
    checker.close()
    assert checker.ok and not checker.stack, part[-200:]
    assert not _BROKEN_ENTITY.search(part), part
    assert re.search(r"<[^>]*$", part) is None, part[-80:]
    assert _HTML.visible_length(part) <= limit


# --- plain text: cut first, escape after ---------------------------------


def test_plain_split_prefers_paragraphs_and_keeps_every_word() -> None:
    paragraph = "Речення про аніме. " * 30
    text = "\n\n".join([paragraph.strip()] * 12)
    parts = PlainTextSplitter().split(text, 1000)
    assert len(parts) > 1
    assert all(telegram_length(part) <= 1000 for part in parts)
    assert all(part.endswith(".") for part in parts)
    assert " ".join(parts).split() == text.split()


def test_plain_split_counts_utf16_like_telegram() -> None:
    text = "🌸" * 600
    parts = PlainTextSplitter().split(text, 1000)
    assert [len(part) for part in parts] == [500, 100]


def test_plain_fit_marks_a_cut_with_an_ellipsis() -> None:
    splitter = PlainTextSplitter()
    assert splitter.fit("коротко", 1024) == "коротко"
    cut = splitter.fit("слово " * 400, 100)
    assert cut.endswith("слово" + ELLIPSIS)
    assert telegram_length(cut) <= 100


def test_plain_split_reopens_a_code_fence() -> None:
    text = "```python\n" + "x = 1\n" * 900 + "```"
    parts = TEXT_LAYOUT.split(text, html=False)
    assert len(parts) == 2
    for part in parts:
        assert part.startswith('<pre><code class="language-python">')
        assert_telegram_html(part, MESSAGE_LIMIT)


def test_layout_escapes_after_cutting_plain_text() -> None:
    text = "**Жирно** & <script> " + "A & B < C. " * 800
    parts = TEXT_LAYOUT.split(text, html=False)
    assert len(parts) > 1
    assert parts[0].startswith("<b>Жирно</b> &amp; &lt;script&gt;")
    for part in parts:
        assert_telegram_html(part, MESSAGE_LIMIT)


def test_layout_caption_from_plain_text_never_ends_inside_an_entity() -> None:
    caption = TEXT_LAYOUT.caption("Tom & Jerry " * 200, html=False)
    assert caption.endswith(ELLIPSIS)
    assert_telegram_html(caption, CAPTION_LIMIT)


# --- trusted HTML: split by visible length, tags stay balanced -----------


def _long_html(words: int = 400) -> str:
    return (
        "<b>Заголовок &amp; ко</b>\n"
        f"<blockquote expandable>{'слово ' * words}</blockquote>\n"
        '<a href="https://example.test/a?b=1&amp;c=2">джерело</a>'
    )


def test_html_split_closes_and_reopens_open_tags() -> None:
    parts = _HTML.split(_long_html(), MESSAGE_LIMIT, first_limit=CAPTION_LIMIT)
    assert len(parts) == 2
    assert_telegram_html(parts[0], CAPTION_LIMIT)
    assert_telegram_html(parts[1], MESSAGE_LIMIT)
    assert parts[0].endswith("</blockquote>")
    assert parts[1].startswith("<blockquote expandable>")
    assert parts[1].endswith('<a href="https://example.test/a?b=1&amp;c=2">джерело</a>')


def test_html_split_keeps_short_markup_untouched() -> None:
    markup = "<b>Tom &amp; Jerry</b> &lt;3"
    assert _HTML.split(markup, MESSAGE_LIMIT) == [markup]
    assert _HTML.fit(markup, CAPTION_LIMIT) == markup


def test_html_fit_puts_the_ellipsis_inside_open_tags() -> None:
    caption = _HTML.fit(_long_html(), CAPTION_LIMIT)
    assert caption.endswith(ELLIPSIS + "</blockquote>")
    assert_telegram_html(caption, CAPTION_LIMIT)


def test_html_split_never_cuts_an_entity() -> None:
    markup = "<i>" + "&amp;" * 3000 + "</i>"
    parts = _HTML.split(markup, MESSAGE_LIMIT, first_limit=CAPTION_LIMIT)
    assert len(parts) == 2
    for part in parts:
        assert_telegram_html(part, MESSAGE_LIMIT)


# --- delivery --------------------------------------------------------------


def _message(chat_type: str = "private") -> Message:
    chat = (
        Chat(id=7, type="private", first_name="Оля")
        if chat_type == "private"
        else Chat(id=-100, type="supergroup", title="Кафе")
    )
    return Message(
        message_id=10,
        date=datetime(2026, 12, 23, 12, 0, 0),
        chat=chat,
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="розкажи довго",
    )


class _Sink:
    def __init__(self, chat_type: str = "private") -> None:
        self._inner = _message(chat_type)
        self.chat = self._inner.chat
        self.calls: list[tuple[str, str, object]] = []
        self._next_id = 100

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    def _sent(self) -> SimpleNamespace:
        self._next_id += 1
        return SimpleNamespace(message_id=self._next_id)

    async def reply(self, text: str, **kwargs):
        self.calls.append(("reply", text, kwargs.get("reply_markup")))
        return self._sent()

    async def answer(self, text: str, **kwargs):
        self.calls.append(("answer", text, kwargs.get("reply_markup")))
        return self._sent()

    async def reply_photo(self, photo, caption=None, **kwargs):
        self.calls.append(("reply_photo", caption or "", kwargs.get("reply_markup")))
        return self._sent()

    async def answer_photo(self, photo, caption=None, **kwargs):
        self.calls.append(("answer_photo", caption or "", kwargs.get("reply_markup")))
        return self._sent()


class _Bot:
    def __init__(self) -> None:
        self.drafts: list[str] = []

    async def send_message_draft(self, chat_id, draft_id, text=None, **kwargs) -> None:
        self.drafts.append(text or "")

    async def send_chat_action(self, chat_id, action) -> None:
        return None

    async def send_sticker(self, *args, **kwargs):
        return None


class _Turns:
    def __init__(self) -> None:
        self.recorded: list[int] = []

    async def record_sent_reply(self, *, message_id: int, **kwargs) -> None:
        self.recorded.append(message_id)


def _screen() -> Screen:
    return Screen(text="", rows=((Button(text="Ще", callback_data="cb:1:more"),),))


async def _deliver(sink: _Sink, outgoing: OutgoingMessage, *, chat_type: str, screen=None):
    bot, turns = _Bot(), _Turns()
    await send_turn_result(
        bot=bot,  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=TurnResult(
            kind="reply",
            messages=(outgoing,),
            chat_id=sink.chat.id,
            user_id=7,
            language="uk",
            chat_type=chat_type,
            screen=screen,
        ),
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=turns,  # type: ignore[arg-type]
    )
    return bot, turns


@pytest.mark.asyncio
async def test_long_dm_reply_splits_with_buttons_on_the_last_part() -> None:
    sink = _Sink()
    text = "Довга відповідь про **Frieren** & друзів. " * 300
    bot, turns = await _deliver(sink, OutgoingMessage(text=text), chat_type="private", screen=_screen())
    kinds = [kind for kind, _text, _markup in sink.calls]
    assert kinds[0] == "reply" and set(kinds[1:]) == {"answer"} and len(kinds) >= 3
    for _kind, body, _markup in sink.calls:
        assert_telegram_html(body, MESSAGE_LIMIT)
    markups = [markup for _kind, _text, markup in sink.calls]
    assert markups[-1] is not None and all(markup is None for markup in markups[:-1])
    assert turns.recorded == [101 + index for index in range(len(kinds))]
    assert bot.drafts and _HTML.visible_length(bot.drafts[0]) <= MESSAGE_LIMIT


@pytest.mark.asyncio
async def test_long_group_reply_stays_one_message() -> None:
    sink = _Sink("supergroup")
    await _deliver(sink, OutgoingMessage(text="Tom & Jerry. " * 500), chat_type="supergroup")
    assert [kind for kind, _text, _markup in sink.calls] == ["reply"]
    body = sink.calls[0][1]
    assert body.endswith(ELLIPSIS)
    assert_telegram_html(body, MESSAGE_LIMIT)


@pytest.mark.asyncio
async def test_long_dm_photo_caption_continues_in_text(tmp_path) -> None:
    photo = tmp_path / "card.png"
    photo.write_bytes(b"png")
    sink = _Sink()
    outgoing = OutgoingMessage(text=_long_html(900), html=True, photo_path=str(photo))
    await _deliver(sink, outgoing, chat_type="private")
    kinds = [kind for kind, _text, _markup in sink.calls]
    assert kinds == ["reply_photo", "answer", "answer"]
    assert_telegram_html(sink.calls[0][1], CAPTION_LIMIT)
    for _kind, body, _markup in sink.calls[1:]:
        assert_telegram_html(body, MESSAGE_LIMIT)


def test_reply_parts_group_photo_caption_is_one_fitted_part() -> None:
    parts = reply_parts(_long_html(), html=True, private=False, caption=True)
    assert len(parts) == 1
    assert_telegram_html(parts[0], CAPTION_LIMIT)


@pytest.mark.asyncio
async def test_poster_caption_is_cut_as_plain_text_before_escaping() -> None:
    sink = _Sink()
    sent = await _send_poster(
        bot=_Bot(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=TurnResult(
            kind="reply",
            chat_id=7,
            poster_title="x",
            poster_caption="Tom & Jerry " * 120,
            poster_url="https://example.test/p.jpg",
        ),
        poster_lookup=None,
        send_kwargs={},
    )
    assert sent is True
    caption = sink.calls[0][1]
    assert caption.endswith(ELLIPSIS)
    assert_telegram_html(caption, CAPTION_LIMIT)


@pytest.mark.asyncio
async def test_callback_photo_caption_fits_without_slicing_html() -> None:
    sink = _Sink()
    outcome = CallbackOutcome(photo_url="https://example.test/card.png", photo_caption=_long_html())
    await delivery.deliver_media(sink, outcome)
    kind, caption, _markup = sink.calls[0]
    assert kind == "answer_photo"
    assert_telegram_html(caption, CAPTION_LIMIT)


def test_watch_report_cuts_findings_before_escaping() -> None:
    body = format_report(
        ResearchReport(
            title="Новини & чутки",
            findings="A & B <tag> " * 1000,
            sources=("https://example.test/?a=1&b=2",),
        )
    )
    assert_telegram_html(body, REPORT_LIMIT)
    assert ELLIPSIS in body
    assert body.endswith('<a href="https://example.test/?a=1&amp;b=2">https://example.test/?a=1&amp;b=2</a>')
