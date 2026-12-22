"""Live alien-vote thread: poll ask, button menu with photo, added option."""

from __future__ import annotations

import pytest

from tests.yuko.fakes import FakeFailingAnime, FakePollDrafter
from tests.yuko.helpers import turn
from tests.yuko.test_polls import _tokens, _wired
from yuko.domain.poll import PollDraft
from yuko.domain.turn import ReplyDraft
from yuko.integrations.franchise import CatalogRegistry
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.polls import (
    looks_like_poll_ask,
    looks_like_poll_option_add,
)

ALIEN_DRAFT = PollDraft(
    question="Хто з них краще?",
    options=("Аеліта", "Зорг", "Ксенон", "Вега"),
    language="uk",
)
POLL_ASK = "Зроби опитування хто з них краще"
MENU_ASK = "Зроби меню , з кнопочками і текстом , і фото"
OPTION_ADD = "А як же кішкодівчата у сузір'ї Ліра?"
FALSE_SENT = "Надіслала опитування.\n1. Аеліта\n2. Зорг\nЯ не вмію робити кнопки."


async def _seed_vote(sessions, *, chat_id: int = -100) -> None:
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=chat_id,
        thread_id=0,
        user_id=99,
        role="assistant",
        content="Фан-голос: хто з них краще?",
    )
    await messages.add(chat_id=chat_id, thread_id=0, user_id=8, role="user", content="Аеліта")
    await messages.add(chat_id=chat_id, thread_id=0, user_id=9, role="user", content="Зорг")
    await messages.add(chat_id=chat_id, thread_id=0, user_id=8, role="user", content="Ксенон")
    await messages.add(chat_id=chat_id, thread_id=0, user_id=9, role="user", content="Вега")


def _assert_button_menu(result, *, question: str, options: tuple[str, ...]) -> None:
    assert result.kind == "poll"
    assert result.poll_prompt is not None
    text = result.poll_prompt.screen.text
    assert "Чернетка опитування" in text
    assert question in text
    for option in options:
        assert option in text
    assert "Надіслала опитування" not in text
    verbs = {verb for _token, verb in _tokens(result.poll_prompt.screen)}
    assert verbs == {"yes", "fix", "no"}
    assert result.poll_prompt.screen.rows


@pytest.mark.asyncio
async def test_who_is_better_poll_ask_drafts_buttons_not_fake_sent(sessions) -> None:
    await _seed_vote(sessions)
    turns, _polls, _callbacks, drafter, client, reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(ALIEN_DRAFT),
    )
    reply.draft = ReplyDraft(text=FALSE_SENT, language="uk")
    result = await turns.handle(turn(text=POLL_ASK, display_name="Олександр"))
    _assert_button_menu(result, question="Хто з них краще?", options=ALIEN_DRAFT.options)
    assert drafter.calls == 1
    assert client.sent == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_button_menu_ask_publishes_text_buttons_and_photo(sessions) -> None:
    await _seed_vote(sessions)
    turns, _polls, _callbacks, _drafter, client, reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(ALIEN_DRAFT),
    )
    reply.draft = ReplyDraft(text=FALSE_SENT, language="uk")
    result = await turns.handle(turn(text=MENU_ASK, display_name="Олександр"))
    _assert_button_menu(result, question="Хто з них краще?", options=ALIEN_DRAFT.options)
    assert result.poster_url
    assert result.poll_prompt is not None
    assert result.poll_prompt.photo_url == result.poster_url
    assert client.sent == []
    assert reply.calls == 0


@pytest.mark.asyncio
async def test_button_menu_without_image_still_sends_buttons(sessions) -> None:
    await _seed_vote(sessions)
    turns, polls, _callbacks, _drafter, client, reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(ALIEN_DRAFT),
    )
    turns._anime = FakeFailingAnime()
    turns._catalogs = CatalogRegistry(())
    reply.draft = ReplyDraft(text=FALSE_SENT, language="uk")
    result = await turns.handle(turn(text=MENU_ASK))
    _assert_button_menu(result, question="Хто з них краще?", options=ALIEN_DRAFT.options)
    assert not result.poster_url
    assert result.poll_prompt is not None
    assert not result.poll_prompt.photo_url
    assert client.sent == []
    assert reply.calls == 0
    assert polls is not None


@pytest.mark.asyncio
async def test_added_option_republishes_updated_menu(sessions) -> None:
    await _seed_vote(sessions)
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=8, first_name="Habib", language_code="uk")
    turns, _polls, _callbacks, _drafter, client, reply, _intent, pending = await _wired(
        sessions,
        drafter=FakePollDrafter(ALIEN_DRAFT),
    )
    reply.draft = ReplyDraft(text="Додаємо Ліранські котолюди.", language="uk")
    drafted = await turns.handle(turn(text=POLL_ASK, display_name="Олександр"))
    _assert_button_menu(drafted, question="Хто з них краще?", options=ALIEN_DRAFT.options)
    menu = await turns.handle(turn(text=MENU_ASK, telegram_message_id=11, display_name="Олександр"))
    _assert_button_menu(menu, question="Хто з них краще?", options=ALIEN_DRAFT.options)
    assert menu.poster_url
    updated = await turns.handle(
        turn(
            text=OPTION_ADD,
            user_id=8,
            display_name="Habib",
            telegram_message_id=12,
        )
    )
    assert looks_like_poll_option_add(OPTION_ADD)
    _assert_button_menu(
        updated,
        question="Хто з них краще?",
        options=(*ALIEN_DRAFT.options, "кішкодівчата у сузір'ї Ліра"),
    )
    assert updated.poster_url
    assert client.sent == []
    assert reply.calls == 0
    open_drafts = await pending.list_open_for_owner(7, kind="poll_draft")
    assert open_drafts
    assert "кішкодівчата у сузір'ї Ліра" in open_drafts[0].payload["options"]


@pytest.mark.asyncio
async def test_option_add_after_described_poll_still_publishes_menu(sessions) -> None:
    """If an earlier poll ask never left a draft, the follow-up still publishes one."""
    await _seed_vote(sessions)
    messages = PostgresMessageRepository(sessions)
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=7,
        role="user",
        content=POLL_ASK,
    )
    await messages.add(
        chat_id=-100,
        thread_id=0,
        user_id=99,
        role="assistant",
        content=FALSE_SENT,
    )
    turns, _polls, _callbacks, _drafter, client, reply, _intent, _pending = await _wired(
        sessions,
        drafter=FakePollDrafter(ALIEN_DRAFT),
    )
    reply.draft = ReplyDraft(text="Додаємо п'ятий варіант.", language="uk")
    result = await turns.handle(turn(text=OPTION_ADD, user_id=7, telegram_message_id=13))
    assert looks_like_poll_ask(POLL_ASK)
    assert result.kind == "poll"
    assert result.poll_prompt is not None
    text = result.poll_prompt.screen.text
    assert "Чернетка опитування" in text
    assert "кішкодівчата у сузір'ї Ліра" in text
    verbs = {verb for _token, verb in _tokens(result.poll_prompt.screen)}
    assert verbs == {"yes", "fix", "no"}
    assert "Надіслала опитування" not in text
    assert client.sent == []
    assert reply.calls == 0


def test_live_followup_looks_like_option_add() -> None:
    assert looks_like_poll_option_add(OPTION_ADD)
    assert not looks_like_poll_option_add("Юко, привіт")


@pytest.mark.asyncio
async def test_poll_prompt_sends_photo_with_caption_and_buttons() -> None:
    from datetime import datetime

    from aiogram.types import Chat, Message, User

    from yuko.domain.poll import PollPrompt
    from yuko.domain.turn import TurnResult
    from yuko.domain.view import Button, Screen
    from yuko.services.stickers import StickerCatalog, StickerCooldown
    from yuko.telegram.presenters.send import send_turn_result

    inner = Message(
        message_id=10,
        date=datetime(2026, 12, 22, 12, 0, 0),
        chat=Chat(id=7, type="private", first_name="Олександр"),
        from_user=User(id=7, is_bot=False, first_name="Олександр", language_code="uk"),
        text=MENU_ASK,
    )

    class _Sink:
        def __init__(self) -> None:
            self.photos: list[tuple[str, str, object]] = []
            self.answers: list[str] = []
            self.chat = inner.chat

        def __getattr__(self, name: str):
            return getattr(inner, name)

        async def answer_photo(self, photo, caption=None, **kwargs):
            self.photos.append((photo, caption or "", kwargs.get("reply_markup")))
            return inner

        async def answer(self, text: str, **kwargs):
            self.answers.append(text)
            return inner

        async def reply(self, text: str, **kwargs):
            self.answers.append(text)
            return inner

    class _Bot:
        async def send_chat_action(self, chat_id, action) -> None:
            return None

    class _Turns:
        async def record_sent_reply(self, **kwargs) -> None:
            return None

    sink = _Sink()
    screen = Screen(
        text="Чернетка опитування. Надіслати чи виправити?\n<b>Хто з них краще?</b>",
        rows=((Button("Надіслати", callback_data="cb:1:yes"),),),
    )
    result = TurnResult(
        kind="poll",
        messages=(),
        chat_id=7,
        user_id=7,
        language="uk",
        chat_type="private",
        poll_prompt=PollPrompt(screen=screen, photo_url="https://example.test/poster.jpg"),
        poster_url="https://example.test/poster.jpg",
        screen=screen,
    )
    await send_turn_result(
        bot=_Bot(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        catalog=StickerCatalog.load(),
        cooldown=StickerCooldown(),
        turns=_Turns(),  # type: ignore[arg-type]
    )
    assert sink.photos
    photo, caption, markup = sink.photos[0]
    assert photo == "https://example.test/poster.jpg"
    assert "Хто з них краще?" in caption
    assert markup is not None
    assert sink.answers == []
