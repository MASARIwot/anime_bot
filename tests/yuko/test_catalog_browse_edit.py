"""Catalog browse Telegram delivery: REPLACE edit path vs STACK / send fallback."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from aiogram.types import BufferedInputFile

from yuko.domain.ops import MediaFile
from yuko.domain.view import Button, CallbackOutcome, PresentMode, Screen
from yuko.telegram.presenters import callback_delivery as delivery


class _FakeOps:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.puts: list[tuple[str, str]] = []

    async def get_media(self, content_key: str) -> MediaFile | None:
        file_id = self.store.get(content_key)
        if file_id is None:
            return None
        return MediaFile(
            content_key=content_key,
            file_id=file_id,
            created_at=datetime.now(timezone.utc),
        )

    async def put_media(self, content_key: str, file_id: str) -> MediaFile:
        self.store[content_key] = file_id
        self.puts.append((content_key, file_id))
        return MediaFile(
            content_key=content_key,
            file_id=file_id,
            created_at=datetime.now(timezone.utc),
        )


class _FakeImages:
    def __init__(self, mapping: dict[str, bytes] | None = None) -> None:
        self.mapping = mapping or {}
        self.fetches: list[str] = []

    def get(self, url: str) -> bytes | None:
        return self.mapping.get(url)

    async def fetch(self, url: str) -> bytes | None:
        self.fetches.append(url)
        return self.mapping.get(url)


class _Sink:
    def __init__(
        self,
        *,
        has_photo: bool = False,
        edit_media_ok: bool = True,
        edit_text_ok: bool = True,
        answer_photo_ok: bool = True,
        new_file_id: str = "new-photo",
    ) -> None:
        self.photo = (SimpleNamespace(file_id="old"),) if has_photo else None
        self.chat = SimpleNamespace(id=-100)
        self.message_id = 40
        self.message_thread_id = None
        self.is_topic_message = False
        self.edit_media_ok = edit_media_ok
        self.edit_text_ok = edit_text_ok
        self.answer_photo_ok = answer_photo_ok
        self.new_file_id = new_file_id
        self.calls: list[tuple] = []

    async def edit_media(self, media, reply_markup=None):
        self.calls.append(("edit_media", getattr(media, "media", media), getattr(media, "caption", None)))
        if not self.edit_media_ok:
            raise RuntimeError("editMessageMedia rejected")
        self.photo = (SimpleNamespace(file_id=self.new_file_id),)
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
        if not self.answer_photo_ok:
            raise RuntimeError("sendPhoto rejected")
        return SimpleNamespace(
            message_id=90,
            photo=(SimpleNamespace(file_id=self.new_file_id),),
        )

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
        present=PresentMode.REPLACE,
        cache_key="catalog-browse:test:fulgrim",
    )


def _menu_screen() -> Screen:
    return Screen(
        text="<b>Примархи</b>\n\nОбери ім'я",
        rows=((Button(text="Гілліман", callback_data="cb:1:open"),),),
        html=True,
    )


@pytest.mark.asyncio
async def test_try_edit_photo_uses_edit_media() -> None:
    sink = _Sink(has_photo=True)
    ok = await delivery.try_edit_photo(
        sink, "https://example.test/next.png", "<b>Фульгрим</b>", markup=None
    )
    assert ok is True
    assert [c[0] for c in sink.calls] == ["edit_media"]
    assert sink.calls[0][1] == "https://example.test/next.png"


@pytest.mark.asyncio
async def test_try_edit_photo_false_on_text_message() -> None:
    sink = _Sink(has_photo=False)
    ok = await delivery.try_edit_photo(
        sink, "https://example.test/next.png", "<b>Фульгрим</b>", markup=None
    )
    assert ok is False
    assert sink.calls == []


@pytest.mark.asyncio
async def test_try_edit_photo_false_when_telegram_rejects() -> None:
    sink = _Sink(has_photo=True, edit_media_ok=False)
    ok = await delivery.try_edit_photo(
        sink, "https://example.test/fail.png", "<b>X</b>", markup=None
    )
    assert ok is False
    assert [c[0] for c in sink.calls] == ["edit_media"]


@pytest.mark.asyncio
async def test_deliver_media_edits_when_replace() -> None:
    sink = _Sink(has_photo=True)
    await delivery.deliver_media(sink, _card_outcome(), ops=None)
    assert [c[0] for c in sink.calls] == ["edit_media"]
    assert "answer_photo" not in [c[0] for c in sink.calls]


@pytest.mark.asyncio
async def test_deliver_media_persists_file_id_after_edit() -> None:
    sink = _Sink(has_photo=True, new_file_id="edited-fid")
    ops = _FakeOps()
    await delivery.deliver_media(sink, _card_outcome(), ops=ops)
    assert ops.puts == [("catalog-browse:test:fulgrim", "edited-fid")]


@pytest.mark.asyncio
async def test_deliver_media_reuses_cached_file_id() -> None:
    sink = _Sink(has_photo=True)
    ops = _FakeOps()
    ops.store["catalog-browse:test:fulgrim"] = "cached-fid"
    await delivery.deliver_media(sink, _card_outcome(), ops=ops)
    assert sink.calls[0][1] == "cached-fid"
    assert ops.puts == [("catalog-browse:test:fulgrim", "new-photo")]


@pytest.mark.asyncio
async def test_deliver_media_falls_back_to_send_when_edit_fails() -> None:
    sink = _Sink(has_photo=True, edit_media_ok=False)
    await delivery.deliver_media(
        sink,
        _card_outcome(photo_url="https://example.test/fail.png"),
        ops=None,
    )
    kinds = [c[0] for c in sink.calls]
    assert kinds[0] == "edit_media"
    assert "delete" in kinds
    assert "answer_photo" in kinds
    assert sink.calls[-1][:2] == ("answer_photo", "https://example.test/fail.png")


@pytest.mark.asyncio
async def test_deliver_media_uploads_disk_bytes_when_url_send_fails() -> None:
    sink = _Sink(has_photo=False)
    # Cold disk (get miss) → URL first; URL fails → fetch bytes and retry upload.
    attempts = {"n": 0}

    async def _answer_photo(photo, caption=None, **kwargs):
        attempts["n"] += 1
        sink.calls.append(("answer_photo", photo, caption))
        if attempts["n"] == 1:
            raise RuntimeError("sendPhoto rejected URL")
        return SimpleNamespace(
            message_id=90,
            photo=(SimpleNamespace(file_id="uploaded-fid"),),
        )

    sink.answer_photo = _answer_photo  # type: ignore[method-assign]

    class _FetchOnly:
        def __init__(self) -> None:
            self.fetches: list[str] = []

        def get(self, url: str) -> bytes | None:
            return None

        async def fetch(self, url: str) -> bytes | None:
            self.fetches.append(url)
            return b"\xff\xd8\xfffake"

    images = _FetchOnly()
    ops = _FakeOps()
    await delivery.deliver_media(
        sink,
        _card_outcome(),
        ops=ops,
        images=images,
    )
    assert attempts["n"] == 2
    assert images.fetches == ["https://example.test/next.png"]
    assert isinstance(sink.calls[-1][1], BufferedInputFile)
    assert ops.puts == [("catalog-browse:test:fulgrim", "uploaded-fid")]


@pytest.mark.asyncio
async def test_deliver_media_prefers_warm_disk_bytes_over_url() -> None:
    sink = _Sink(has_photo=False)
    images = _FakeImages({"https://example.test/next.png": b"\xff\xd8\xffwarm"})
    await delivery.deliver_media(sink, _card_outcome(), ops=None, images=images)
    assert [c[0] for c in sink.calls] == ["delete", "answer_photo"]
    assert isinstance(sink.calls[-1][1], BufferedInputFile)
    assert images.fetches == []


@pytest.mark.asyncio
async def test_deliver_media_text_to_photo_deletes_then_sends() -> None:
    sink = _Sink(has_photo=False)
    await delivery.deliver_media(sink, _card_outcome(), ops=None)
    assert [c[0] for c in sink.calls] == ["delete", "answer_photo"]


@pytest.mark.asyncio
async def test_deliver_media_stack_sends_without_edit() -> None:
    sink = _Sink(has_photo=True)
    rows = ((Button(text="Back", callback_data="cb:b:open"),),)
    outcome = CallbackOutcome(
        post=Screen(text="poster", rows=rows, html=True),
        photo_url="https://example.test/anime.png",
        photo_caption="Anime",
        changed=True,
        present=PresentMode.STACK,
    )
    await delivery.deliver_media(sink, outcome, ops=None)
    assert [c[0] for c in sink.calls] == ["answer_photo"]


@pytest.mark.asyncio
async def test_edit_or_replace_text_edits_text_message() -> None:
    sink = _Sink(has_photo=False)
    edited_id = await delivery.edit_or_replace_text(
        sink,
        screen=_menu_screen(),
        markup=None,
        mode=PresentMode.REPLACE,
        fallback_id=40,
    )
    assert edited_id == 40
    assert [c[0] for c in sink.calls] == ["edit_text"]
    assert "Примархи" in sink.calls[0][1]


@pytest.mark.asyncio
async def test_edit_or_replace_text_photo_to_menu_deletes_and_sends() -> None:
    sink = _Sink(has_photo=True)
    edited_id = await delivery.edit_or_replace_text(
        sink,
        screen=_menu_screen(),
        markup=None,
        mode=PresentMode.REPLACE,
        fallback_id=40,
    )
    assert edited_id == 91
    assert [c[0] for c in sink.calls] == ["delete", "answer"]
    assert "Примархи" in sink.calls[-1][1]
