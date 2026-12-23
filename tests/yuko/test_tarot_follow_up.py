"""A Telegram reply to a dealt spread reads the stored whole spread (#140).

Live on a26e56c: the spread's ``bot_messages.snippet`` held the full
``history_text``, yet «Юко що думаєш ?» as a reply to the spread photo answered
only about the page-1 card. The reply pulled in Yuko's own card photo, so the
turn became a vision read of that one picture («[photo] …», "Analyze the
image"), and the group brief-length rule clipped the answer to two sentences.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Chat, Message, PhotoSize, User

from tests.yuko.test_taro_command import _feed, _message, bot  # noqa: F401
from tests.yuko.test_tarot_analysis import (
    CARDS,
    GROUP,
    LIVE_ASK,
    LIVE_QUESTION,
    _sent_photo_id,
    _wire_spread_bot,
)
from yuko.domain.memory import BotMessage
from yuko.domain.replied import RepliedBotMessage
from yuko.domain.reply_length import ReplyLength, ReplyLengthPolicy
from yuko.domain.tarot import TAROT_SPREAD_KIND
from yuko.domain.turn import ReplyDraft
from yuko.services.recall import THREAD_LIMIT
from yuko.telegram.handlers import messages

BOT_ID = 106101106
CARD_PHOTO = b"\xff\xd8page-one-card\xff\xd9"


def _plain(caption: str) -> str:
    return re.sub(r"<[^>]+>", "", caption)


def _reply_to_bot_photo(*, sent_id: int, caption: str, text: str = "Юко що думаєш ?") -> Message:
    """The live shape: a text reply whose target is Yuko's photo with the page caption."""
    chat = Chat(id=GROUP, type="supergroup", title="Кафе")
    target = Message(
        message_id=sent_id,
        date=datetime.now(timezone.utc),
        chat=chat,
        from_user=User(id=BOT_ID, is_bot=True, first_name="Yuko-chan", username="mvsyukobot"),
        photo=[PhotoSize(file_id="bot-photo", file_unique_id="bot-photo-u", width=600, height=1000, file_size=40_000)],
        caption=_plain(caption),
    )
    return Message(
        message_id=sent_id + 50,
        date=datetime.now(timezone.utc),
        chat=chat,
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text=text,
        reply_to_message=target,
    )


async def _bury_history(messages_repo) -> None:
    """A busy chat: the dealt spread falls out of the recent lines recall loads."""
    for index in range(THREAD_LIMIT + 5):
        await messages_repo.add(
            chat_id=GROUP, thread_id=0, user_id=7, role="user", content=f"офтоп {index}"
        )


def _dealt(action) -> list[tuple[str, bool]]:
    return [(CARDS[item["key"]].title_uk, bool(item["reversed"])) for item in action.payload["cards"]]


def _assert_whole_spread(model_input: str, dealt: list[tuple[str, bool]]) -> None:
    for title, reversed_ in dealt:
        assert title in model_input
        assert (f"{title} (перевернута)" in model_input) is reversed_
    assert f"«{LIVE_QUESTION}»" in model_input


def _whole_answer(dealt: list[tuple[str, bool]]) -> str:
    (past, _), (now, _), (next_, _) = dealt
    return (
        f"Минуле — {past}: з цього все почалося. "
        f"Зараз — {now}: це головне на сьогодні. "
        f"Далі — {next_}: туди хилиться тиждень. "
        f"На «{LIVE_QUESTION}» карти кажуть про настрій, а не про події. "
        "Тримайся своїх і не поспішай."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("flips", [(), ("p1",), ("p1", "p2")])
async def test_reply_to_the_spread_photo_gives_the_model_the_whole_stored_spread(
    sessions, bot, flips: tuple[str, ...]  # noqa: F811
) -> None:
    dp, _tarot, callbacks, pending, messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    try:
        photos, _texts = await _feed(
            dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
    finally:
        messages.router._parent_router = None
    assert len(photos) == 1
    caption, sent_id = photos[0], _sent_photo_id(bot)
    action = (await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND))[0]
    dealt = _dealt(action)
    assert any(reversed_ for _title, reversed_ in dealt)
    for verb in flips:
        flipped = await callbacks.handle(f"cb:{action.id}:{verb}", actor_id=8, chat_id=GROUP, message_id=sent_id)
        caption = flipped.photo_caption
    await _bury_history(messages_repo)
    reply.draft = ReplyDraft(text=_whole_answer(dealt), language="uk")
    download = AsyncMock(return_value=CARD_PHOTO)
    bot.download = download
    try:
        _photos, texts = await _feed(dp, bot, _reply_to_bot_photo(sent_id=sent_id, caption=caption))
    finally:
        messages.router._parent_router = None

    assert reply.calls == 1
    assert reply.last_images == ()
    download.assert_not_awaited()
    assert "Analyze the image" not in reply.last_user_text
    assert "[photo] Юко що думаєш" not in reply.last_user_text
    _assert_whole_spread(reply.last_user_text, dealt)
    assert "This is that whole message" in reply.last_user_text
    length = ReplyLengthPolicy()
    assert length.instruction(ReplyLength.BRIEF) not in reply.last_system
    assert length.instruction(ReplyLength.OPEN) in reply.last_system
    assert texts and all(title in texts[-1] for title, _ in dealt)
    assert f"«{LIVE_QUESTION}»" in texts[-1]
    still_open = await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND)
    assert [item.payload["cards"] for item in still_open] == [action.payload["cards"]]


@pytest.mark.asyncio
async def test_reply_to_the_spread_injects_the_stored_snippet_once(sessions, bot) -> None:  # noqa: F811
    """#142: the stored spread must reach the reply model once, not twice."""
    dp, _tarot, _callbacks, pending, messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    try:
        photos, _texts = await _feed(
            dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
    finally:
        messages.router._parent_router = None
    caption, sent_id = photos[0], _sent_photo_id(bot)
    action = (await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND))[0]
    dealt = _dealt(action)
    stored = await messages_repo.get_bot_message(GROUP, sent_id)
    assert stored is not None and stored.full_text
    await _bury_history(messages_repo)
    reply.draft = ReplyDraft(text=_whole_answer(dealt), language="uk")
    try:
        await _feed(dp, bot, _reply_to_bot_photo(sent_id=sent_id, caption=caption))
    finally:
        messages.router._parent_router = None

    cue = RepliedBotMessage.from_stored(stored).cue()
    assert reply.calls == 1
    assert reply.last_user_text.count(cue) == 1
    assert reply.last_user_text.count(stored.snippet) == 1
    _assert_whole_spread(reply.last_user_text, dealt)
    assert "This is that whole message" in reply.last_user_text


@pytest.mark.asyncio
async def test_the_page_caption_alone_fails_the_whole_spread_check(sessions, bot) -> None:  # noqa: F811
    """Control: what a caption-only or page-1-only path sees is not the whole spread."""
    dp, _tarot, _callbacks, pending, _messages_repo, _reply, _intent = await _wire_spread_bot(sessions)
    try:
        photos, _texts = await _feed(
            dp, bot, _message(text=LIVE_ASK, chat_id=GROUP, chat_type="supergroup", language_code="uk")
        )
    finally:
        messages.router._parent_router = None
    action = (await pending.list_open_in_chat(GROUP, kind=TAROT_SPREAD_KIND))[0]
    dealt = _dealt(action)
    page_one = _plain(photos[0])
    with pytest.raises(AssertionError):
        _assert_whole_spread(page_one, dealt)
    with pytest.raises(AssertionError):
        _assert_whole_spread(f"[User replied to message: '[photo] {page_one[:500]}']", dealt)


@pytest.mark.asyncio
async def test_reply_to_a_plain_bot_photo_still_reads_the_picture(sessions, bot) -> None:  # noqa: F811
    """A poster or other bot photo stored as a short excerpt keeps the vision path."""
    dp, _tarot, _callbacks, _pending, messages_repo, reply, _intent = await _wire_spread_bot(sessions)
    await messages_repo.add_bot_message(
        chat_id=GROUP, message_id=4242, user_id=7, snippet="ARIA The ANIMATION — постер"
    )
    download = AsyncMock(return_value=CARD_PHOTO)
    bot.download = download
    try:
        await _feed(
            dp,
            bot,
            _reply_to_bot_photo(sent_id=4242, caption="ARIA The ANIMATION — постер", text="Юко хто це на фото?"),
        )
    finally:
        messages.router._parent_router = None
    assert reply.calls == 1
    assert reply.last_images == (CARD_PHOTO,)
    assert "Analyze the image" in reply.last_user_text


@pytest.mark.asyncio
async def test_record_sent_reply_marks_a_spread_as_the_whole_message(sessions) -> None:
    dp, _tarot, _callbacks, _pending, messages_repo, _reply, _intent = await _wire_spread_bot(sessions)
    turns = dp["turns"]
    await turns.record_sent_reply(
        chat_id=GROUP, message_id=1, user_id=7, snippet="<b>caption</b>", reply_context="Розклад таро: …"
    )
    await turns.record_sent_reply(chat_id=GROUP, message_id=2, user_id=7, snippet="звичайна відповідь")
    spread = await messages_repo.get_bot_message(GROUP, 1)
    plain = await messages_repo.get_bot_message(GROUP, 2)
    assert spread is not None and spread.full_text and spread.snippet == "Розклад таро: …"
    assert plain is not None and not plain.full_text


def test_replied_cue_and_media_rule() -> None:
    stamp = datetime(2026, 12, 23, tzinfo=timezone.utc)
    whole = RepliedBotMessage.from_stored(
        BotMessage(chat_id=1, message_id=2, user_id=3, snippet="Розклад таро", created_at=stamp, full_text=True)
    )
    excerpt = RepliedBotMessage(snippet="постер")
    assert whole.whole and not whole.reads_replied_media
    assert "This is that whole message" in whole.cue() and "'Розклад таро'" in whole.cue()
    assert excerpt.reads_replied_media
    assert excerpt.cue() == "[User replied to your message: 'постер']"
    assert RepliedBotMessage(snippet="").cue() == "[User replied to your message]"


def test_a_reply_about_a_whole_message_is_not_clipped_brief() -> None:
    policy = ReplyLengthPolicy()
    assert policy.classify("Юко що думаєш ?", chat_type="supergroup") is ReplyLength.BRIEF
    assert (
        policy.classify("Юко що думаєш ?", chat_type="supergroup", about_whole_message=True)
        is ReplyLength.OPEN
    )
