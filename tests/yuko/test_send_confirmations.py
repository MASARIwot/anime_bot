"""Regression: private confirmation sends must not UnboundLocalError on `sent`."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import Chat, Message, User

from yuko.domain.turn import TurnResult
from yuko.domain.view import ConfirmationPrompt, Screen
from yuko.telegram.presenters.send import send_confirmations


def _message(**overrides) -> Message:
    payload = dict(
        message_id=10,
        date=datetime(2026, 12, 11, 12, 0, 0),
        chat=Chat(id=7, type="private", first_name="Оля"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        text="факт",
    )
    payload.update(overrides)
    return Message(**payload)


def _prompt() -> ConfirmationPrompt:
    return ConfirmationPrompt(
        key="favorite",
        value="Mushishi",
        language="en",
        origin_chat_id=7,
        save_action_id="save:1",
        skip_action_id="skip:1",
    )


class _Sink:
    def __init__(self, inner: Message) -> None:
        self._inner = inner
        self.answers: list[str] = []
        self.chat = inner.chat
        self.bot = None
        self.is_topic_message = False
        self.message_thread_id = None

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    async def answer(self, text: str, **kwargs):
        self.answers.append(text)
        return _message(message_id=42, text=text, chat=self.chat)


def _memory() -> MagicMock:
    memory = MagicMock()
    memory.confirmation_screen.return_value = Screen(text="<b>Save favorite?</b>", html=True)
    memory.group_confirmation_notice.return_value = Screen(text="Check your DMs", html=False)
    memory.bind_prompt = AsyncMock()
    memory._pending = MagicMock()
    memory._pending.set_prompt_message_id = AsyncMock()
    return memory


@pytest.mark.asyncio
async def test_send_confirmations_private_chat_does_not_unbound_sent() -> None:
    """Bug repro: `sent` was only assigned inside `if group`, then read outside."""
    sink = _Sink(_message())
    memory = _memory()
    result = TurnResult(
        kind="reply",
        messages=(),
        chat_id=7,
        user_id=7,
        language="en",
        chat_type="private",
        confirmations=(_prompt(),),
    )

    await send_confirmations(
        bot=MagicMock(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        memory=memory,
        privacy=None,
        bot_username="melvoice_bot",
    )

    assert sink.answers
    memory.bind_prompt.assert_awaited_once()
    memory.group_confirmation_notice.assert_not_called()


@pytest.mark.asyncio
async def test_send_confirmations_group_falls_back_to_notice(monkeypatch: pytest.MonkeyPatch) -> None:
    sink = _Sink(
        _message(chat=Chat(id=-100, type="supergroup", title="Café")),
    )
    memory = _memory()
    result = TurnResult(
        kind="reply",
        messages=(),
        chat_id=-100,
        user_id=7,
        language="en",
        chat_type="supergroup",
        confirmations=(_prompt(),),
    )

    async def no_ephemeral(*_args, **_kwargs):
        return None

    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", no_ephemeral)

    await send_confirmations(
        bot=MagicMock(),  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=result,
        memory=memory,
        privacy=None,
        bot_username="melvoice_bot",
    )

    memory.group_confirmation_notice.assert_called_once()
    assert sink.answers
    memory.bind_prompt.assert_awaited_once()
