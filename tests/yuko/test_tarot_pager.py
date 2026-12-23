"""Three-card tarot spreads page on one message; the summary stays put."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiogram.types import FSInputFile

from yuko.domain.view import CallbackOutcome, PresentMode, Screen
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.memory import MemoryService
from yuko.services.privacy import PrivacyService
from yuko.services.tarot import TarotSpreadService
from yuko.telegram.presenters import callback_delivery as delivery
from tests.yuko.fakes import FakeSensitivity
from tests.yuko.helpers import turn, stepping_clock

SPREAD_ASK = "Розклади карти таро"
CHAT_ID = -1001393208724


async def _wire(sessions):
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    facts = PostgresFactRepository(sessions)
    tarot = TarotSpreadService(pending=pending, clock=stepping_clock())
    callbacks = CallbackService(
        pending,
        MemoryService(facts, pending, FakeSensitivity()),
        PrivacyService(users),
        users,
        tarot_spread=tarot,
    )
    return pending, tarot, callbacks


def _summary(text: str) -> str:
    return text.split("<b>Разом:</b> ", 1)[1]


@pytest.mark.asyncio
async def test_pager_flips_cards_and_keeps_the_same_summary(sessions) -> None:
    pending, tarot, callbacks = await _wire(sessions)
    view = await tarot.open_view(
        turn(text=SPREAD_ASK, chat_id=CHAT_ID),
        language="uk",
        chat_id=CHAT_ID,
    )
    assert view is not None and view.prompt is not None and view.screen is not None
    await tarot.bind(view.prompt.action_id, 501)
    first = view.message.text
    assert first.startswith("<b>Минуле — ")
    assert "<b>Разом:</b> " in first
    labels = [button.text for row in view.screen.rows for button in row]
    assert "Попередня" in labels
    assert "Наступна" in labels
    assert any("Минуле" in label for label in labels)
    next_btn = view.screen.rows[0][1]
    flipped = await callbacks.handle(
        next_btn.callback_data,
        actor_id=99,
        chat_id=CHAT_ID,
        message_id=501,
    )
    assert flipped.present is PresentMode.REPLACE
    assert flipped.edit_only is True
    assert flipped.photo_caption is not None
    assert flipped.photo_caption.startswith("<b>Зараз — ")
    assert "<b>Разом:</b> " in flipped.photo_caption
    assert _summary(flipped.photo_caption) == _summary(first)
    assert flipped.photo_path
    assert flipped.post is not None
    third = await callbacks.handle(
        flipped.post.rows[1][2].callback_data,
        actor_id=7,
        chat_id=CHAT_ID,
        message_id=501,
    )
    assert third.photo_caption is not None
    assert third.photo_caption.startswith("<b>Далі — ")
    assert _summary(third.photo_caption) == _summary(first)


@pytest.mark.asyncio
async def test_paging_keeps_the_dealt_spread_after_a_new_deal(sessions) -> None:
    _pending, tarot, callbacks = await _wire(sessions)
    first = await tarot.open_view(
        turn(text="/taro", chat_id=CHAT_ID, telegram_message_id=21),
        language="uk",
        chat_id=CHAT_ID,
    )
    second = await tarot.open_view(
        turn(text="/taro", chat_id=CHAT_ID, telegram_message_id=22),
        language="uk",
        chat_id=CHAT_ID,
    )
    assert first is not None and first.prompt is not None and first.screen is not None
    assert second is not None
    assert _summary(first.message.text) != _summary(second.message.text)
    await tarot.bind(first.prompt.action_id, 521)
    forward = await callbacks.handle(
        first.screen.rows[0][1].callback_data,
        actor_id=7,
        chat_id=CHAT_ID,
        message_id=521,
    )
    assert forward.post is not None and forward.photo_caption is not None
    assert _summary(forward.photo_caption) == _summary(first.message.text)
    back = await callbacks.handle(
        forward.post.rows[1][0].callback_data,
        actor_id=8,
        chat_id=CHAT_ID,
        message_id=521,
    )
    assert back.photo_caption == first.message.text
    assert back.photo_path == first.message.photo_path


@pytest.mark.asyncio
async def test_pager_buttons_work_only_for_that_spread_message(sessions) -> None:
    pending, tarot, callbacks = await _wire(sessions)
    first = await tarot.open_view(
        turn(text=SPREAD_ASK, chat_id=CHAT_ID, telegram_message_id=11),
        language="uk",
        chat_id=CHAT_ID,
    )
    second = await tarot.open_view(
        turn(text="Юко, розклад таро", chat_id=CHAT_ID, telegram_message_id=12),
        language="uk",
        chat_id=CHAT_ID,
    )
    assert first is not None and first.prompt is not None and first.screen is not None
    assert second is not None and second.prompt is not None
    await tarot.bind(first.prompt.action_id, 601)
    await tarot.bind(second.prompt.action_id, 602)
    wrong = await callbacks.handle(
        first.screen.rows[0][1].callback_data,
        actor_id=7,
        chat_id=CHAT_ID,
        message_id=602,
    )
    assert wrong.photo_caption is None
    assert wrong.alert is True
    other_chat = await callbacks.handle(
        first.screen.rows[0][1].callback_data,
        actor_id=7,
        chat_id=-1,
        message_id=601,
    )
    assert other_chat.photo_caption is None
    unbound = await tarot.open_view(
        turn(text=SPREAD_ASK, chat_id=CHAT_ID, telegram_message_id=13),
        language="uk",
        chat_id=CHAT_ID,
    )
    assert unbound is not None and unbound.screen is not None
    early = await callbacks.handle(
        unbound.screen.rows[0][1].callback_data,
        actor_id=7,
        chat_id=CHAT_ID,
        message_id=700,
    )
    assert early.photo_caption is None


@pytest.mark.asyncio
async def test_one_card_open_view_has_no_pager(sessions) -> None:
    pending, tarot, _callbacks = await _wire(sessions)
    view = await tarot.open_view(
        turn(text="витягни одну карту таро", chat_id=CHAT_ID),
        language="uk",
        chat_id=CHAT_ID,
    )
    assert view is not None
    assert view.screen is None
    assert view.prompt is None
    assert "Ця карта" not in view.message.text
    assert "наступний крок" not in view.message.text
    open_spreads = await pending.list_open_in_chat(CHAT_ID, kind="tarot_spread")
    assert open_spreads == []


class _PhotoSink:
    def __init__(self) -> None:
        self.photo = (SimpleNamespace(file_id="old"),)
        self.chat = SimpleNamespace(id=CHAT_ID)
        self.message_id = 501
        self.calls: list[tuple] = []

    async def edit_media(self, media, reply_markup=None):
        self.calls.append(("edit_media", getattr(media, "caption", None)))
        self.photo = (SimpleNamespace(file_id="new"),)
        return self

    async def delete(self):
        self.calls.append(("delete",))

    async def answer_photo(self, photo, caption=None, **kwargs):
        self.calls.append(("answer_photo", caption))
        return SimpleNamespace(message_id=900, photo=(SimpleNamespace(file_id="sent"),))

    async def answer(self, text, reply_markup=None, **kwargs):
        self.calls.append(("answer", text))
        return SimpleNamespace(message_id=901)


@pytest.mark.asyncio
async def test_pager_callback_edits_the_same_photo_message() -> None:
    sink = _PhotoSink()
    outcome = CallbackOutcome(
        post=Screen(text="", html=True),
        photo_path=str(
            __import__("yuko.data.tarot", fromlist=["TAROT_IMAGE_DIR"]).TAROT_IMAGE_DIR
            / "00-fool.jpg"
        ),
        photo_caption="<b>Зараз — Блазень</b>\n\n<b>Разом:</b> test",
        present=PresentMode.REPLACE,
        edit_only=True,
        changed=True,
    )
    await delivery.deliver_media(sink, outcome)
    assert sink.calls == [("edit_media", outcome.photo_caption)]
    assert not any(call[0] in {"answer_photo", "answer", "delete"} for call in sink.calls)


@pytest.mark.asyncio
async def test_failed_pager_edit_does_not_send_a_new_message() -> None:
    sink = _PhotoSink()

    async def boom(media, reply_markup=None):
        sink.calls.append(("edit_media", None))
        raise RuntimeError("editMessageMedia rejected")

    sink.edit_media = boom  # type: ignore[method-assign]
    outcome = CallbackOutcome(
        post=Screen(text="", html=True),
        photo_path=str(
            __import__("yuko.data.tarot", fromlist=["TAROT_IMAGE_DIR"]).TAROT_IMAGE_DIR
            / "00-fool.jpg"
        ),
        photo_caption="<b>Разом:</b> keep",
        present=PresentMode.REPLACE,
        edit_only=True,
        changed=True,
    )
    await delivery.deliver_media(sink, outcome)
    assert sink.calls == [("edit_media", None)]
    assert not any(call[0] in {"answer_photo", "answer", "delete"} for call in sink.calls)


@pytest.mark.asyncio
async def test_local_tarot_photo_resolves_for_edit() -> None:
    from yuko.data.tarot import TAROT_IMAGE_DIR

    path = TAROT_IMAGE_DIR / "00-fool.jpg"
    outcome = CallbackOutcome(photo_path=str(path), edit_only=True)
    resolved = await delivery._resolve_photo(outcome, ops=None, images=None)
    assert isinstance(resolved, FSInputFile)
    assert path.is_file()
