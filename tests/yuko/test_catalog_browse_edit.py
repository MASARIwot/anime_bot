"""Catalog browse Telegram delivery: edit-in-place vs send fallback."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from yuko.domain.view import Button, CallbackOutcome, Screen
from yuko.telegram.handlers import callbacks as cb


class _Sink:
    def __init__(self, *, has_photo: bool = False, edit_media_ok: bool = True, edit_text_ok: bool = True) -> None:
        self.photo = (SimpleNamespace(file_id="old"),) if has_photo else None
        self.chat = SimpleNamespace(id=-100)
        self.message_id = 40
        self.message_thread_id = None
        self.is_topic_message = False
        self.edit_media_ok = edit_media_ok
        self.edit_text_ok = edit_text_ok
        self.calls: list[tuple] = []

    async def edit_media(self, media, reply_markup=None):
        self.calls.append(("edit_media", getattr(media, "media", media), getattr(media, "caption", None)))
        if not self.edit_media_ok:
            raise RuntimeError("editMessageMedia rejected")
        return self

    async def edit_text(self, text, reply_markup=None, **kwargs):
        self.calls.append(("edit_text", text))
        if not self.edit_text_ok:
            raise RuntimeError("editMessageText rejected")
        return self

    async def edit_caption(self, caption=None, reply_markup=None, **kwargs):
        self.calls.append(("edit_caption", caption))
        raise RuntimeError("editMessageCaption unexpected")

    async def edit_reply_markup(self, reply_markup=None):
        self.calls.append(("edit_reply_markup",))
        return self

    async def delete(self):
        self.calls.append(("delete",))
        return True

    async def answer_photo(self, photo, caption=None, **kwargs):
        self.calls.append(("answer_photo", photo, caption))
        return SimpleNamespace(message_id=90, photo=None)

    async def answer(self, text, reply_markup=None, **kwargs):
        self.calls.append(("answer", text))
        return SimpleNamespace(message_id=91)


def _card_outcome(*, photo_url: str = "https://example.test/next.png") -> CallbackOutcome:
    rows = (
        (
            Button(text="Далі", callback_data="cb:n:open"),
            Button(text="Меню", callback_data="cb:m:open"),
        ),
    )
    post = Screen(text="<b>Фульгрим</b>", rows=rows, html=True)
    return CallbackOutcome(
        post=post,
        photo_url=photo_url,
        photo_caption="<b>Фульгрим</b>",
        changed=True,
        edit_in_place=True,
        cache_key="catalog-browse:test:fulgrim",
    )


def _menu_screen() -> Screen:
    return Screen(
        text="<b>Примархи</b>\n\nОбери ім'я",
        rows=((Button(text="Гілліман", callback_data="cb:1:open"),),),
        html=True,
    )


@pytest.mark.asyncio
async def test_try_edit_photo_in_place_uses_edit_media() -> None:
    sink = _Sink(has_photo=True)
    ok = await cb._try_edit_photo_in_place(
        sink, "https://example.test/next.png", "<b>Фульгрим</b>", markup=None
    )
    assert ok is True
    assert [c[0] for c in sink.calls] == ["edit_media"]
    assert sink.calls[0][1] == "https://example.test/next.png"


@pytest.mark.asyncio
async def test_try_edit_photo_in_place_false_on_text_message() -> None:
    sink = _Sink(has_photo=False)
    ok = await cb._try_edit_photo_in_place(
        sink, "https://example.test/next.png", "<b>Фульгрим</b>", markup=None
    )
    assert ok is False
    assert sink.calls == []


@pytest.mark.asyncio
async def test_try_edit_photo_in_place_false_when_telegram_rejects() -> None:
    sink = _Sink(has_photo=True, edit_media_ok=False)
    ok = await cb._try_edit_photo_in_place(
        sink, "https://example.test/fail.png", "<b>X</b>", markup=None
    )
    assert ok is False
    assert [c[0] for c in sink.calls] == ["edit_media"]


@pytest.mark.asyncio
async def test_post_detail_edits_media_when_edit_in_place() -> None:
    sink = _Sink(has_photo=True)
    query = SimpleNamespace(message=sink)
    await cb._post_detail(query, bot=SimpleNamespace(), outcome=_card_outcome(), ops=None)
    assert [c[0] for c in sink.calls] == ["edit_media"]
    assert "answer_photo" not in [c[0] for c in sink.calls]


@pytest.mark.asyncio
async def test_post_detail_falls_back_to_send_when_edit_fails() -> None:
    sink = _Sink(has_photo=True, edit_media_ok=False)
    query = SimpleNamespace(message=sink)
    await cb._post_detail(
        query,
        bot=SimpleNamespace(),
        outcome=_card_outcome(photo_url="https://example.test/fail.png"),
        ops=None,
    )
    kinds = [c[0] for c in sink.calls]
    assert kinds[0] == "edit_media"
    assert "delete" in kinds
    assert "answer_photo" in kinds
    assert sink.calls[-1][:2] == ("answer_photo", "https://example.test/fail.png")


@pytest.mark.asyncio
async def test_post_detail_text_menu_to_photo_deletes_then_sends() -> None:
    sink = _Sink(has_photo=False)
    query = SimpleNamespace(message=sink)
    await cb._post_detail(query, bot=SimpleNamespace(), outcome=_card_outcome(), ops=None)
    assert [c[0] for c in sink.calls] == ["delete", "answer_photo"]


@pytest.mark.asyncio
async def test_post_detail_without_edit_in_place_sends_only() -> None:
    sink = _Sink(has_photo=True)
    rows = ((Button(text="Back", callback_data="cb:b:open"),),)
    outcome = CallbackOutcome(
        post=Screen(text="poster", rows=rows, html=True),
        photo_url="https://example.test/anime.png",
        photo_caption="Anime",
        changed=True,
        edit_in_place=False,
    )
    query = SimpleNamespace(message=sink)
    await cb._post_detail(query, bot=SimpleNamespace(), outcome=outcome, ops=None)
    assert [c[0] for c in sink.calls] == ["answer_photo"]


@pytest.mark.asyncio
async def test_edit_or_replace_text_edits_text_message() -> None:
    sink = _Sink(has_photo=False)
    edited_id = await cb._edit_or_replace_text(
        sink,
        body="<b>Примархи</b>",
        markup=None,
        screen=_menu_screen(),
        edit_in_place=True,
        fallback_id=40,
    )
    assert edited_id == 40
    assert [c[0] for c in sink.calls] == ["edit_text"]


@pytest.mark.asyncio
async def test_edit_or_replace_text_photo_to_menu_deletes_and_sends() -> None:
    sink = _Sink(has_photo=True)
    edited_id = await cb._edit_or_replace_text(
        sink,
        body="<b>Примархи</b>\n\nОбери",
        markup=None,
        screen=_menu_screen(),
        edit_in_place=True,
        fallback_id=40,
    )
    assert edited_id == 91
    assert [c[0] for c in sink.calls] == ["delete", "answer"]
    assert "Примархи" in sink.calls[-1][1]
