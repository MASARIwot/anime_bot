"""Group memory confirmations stay private: ephemeral, then DM, then one notice a day."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.types import Chat, Message, User

from yuko.domain.turn import TurnResult
from yuko.domain.view import ConfirmationPrompt, Screen
from yuko.i18n import en, uk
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


def _prompt(*, language: str = "en", origin_chat_id: int = 7) -> ConfirmationPrompt:
    return ConfirmationPrompt(
        key="favorite",
        value="Mushishi",
        language=language,
        origin_chat_id=origin_chat_id,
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


class _Bot:
    def __init__(self, *, dm_ok: bool = True) -> None:
        self.dm_ok = dm_ok
        self.dms: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **_kwargs):
        if not self.dm_ok:
            raise RuntimeError("bot can't initiate conversation")
        self.dms.append((chat_id, text))
        return _message(
            message_id=77,
            text=text,
            chat=Chat(id=chat_id, type="private", first_name="Оля"),
        )


def _memory(*, language: str = "en") -> MagicMock:
    memory = MagicMock()
    confirm = "Зберегти це?\nfavorite: Mushishi" if language == "uk" else "<b>Save favorite?</b>"
    notice = uk.MEMORY_GROUP_NOTICE if language == "uk" else en.MEMORY_GROUP_NOTICE
    memory.confirmation_screen.return_value = Screen(text=confirm, html=True)
    memory.group_confirmation_notice.return_value = Screen(
        text=notice,
        html=False,
        deep_link_payload="memory",
        deep_link_label=uk.MEMORY_OPEN_DM if language == "uk" else en.MEMORY_OPEN_DM,
    )
    memory.claim_group_confirmation_notice.return_value = True
    memory.release_group_confirmation_notice = MagicMock()
    memory.relocate_prompt = AsyncMock()
    memory.prompt_binding = AsyncMock(return_value=(-100, 0))
    memory.bind_prompt = AsyncMock()
    memory._pending = MagicMock()
    memory._pending.set_prompt_message_id = AsyncMock()
    return memory


def _group_result(*, language: str = "en", prompts: tuple[ConfirmationPrompt, ...] | None = None) -> TurnResult:
    return TurnResult(
        kind="reply",
        messages=(),
        chat_id=-100,
        user_id=7,
        language=language,
        chat_type="supergroup",
        confirmations=prompts or (_prompt(language=language, origin_chat_id=-100),),
    )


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
    memory.claim_group_confirmation_notice.assert_not_called()


@pytest.mark.asyncio
async def test_group_confirmation_uses_ephemeral_and_stays_out_of_the_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sink = _Sink(_message(chat=Chat(id=-100, type="supergroup", title="Café")))
    memory = _memory(language="uk")
    bot = _Bot()

    async def ephemeral_ok(*_args, **_kwargs):
        return _message(message_id=0, chat=Chat(id=-100, type="supergroup", title="Café"))

    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", ephemeral_ok)

    await send_confirmations(
        bot=bot,  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=_group_result(language="uk"),
        memory=memory,
        privacy=None,
        bot_username="mvsyukobot",
    )

    assert sink.answers == []
    assert bot.dms == []
    memory.group_confirmation_notice.assert_not_called()
    memory.bind_prompt.assert_awaited_once()


@pytest.mark.asyncio
async def test_group_confirmation_falls_back_to_dm_not_the_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sink = _Sink(_message(chat=Chat(id=-100, type="supergroup", title="Café")))
    memory = _memory(language="uk")
    bot = _Bot()

    async def no_ephemeral(*_args, **_kwargs):
        return None

    async def send_message(chat_id: int, text: str, **_kwargs):
        memory.relocate_prompt.assert_awaited_once()
        return await _Bot.send_message(bot, chat_id, text)

    bot.send_message = send_message  # type: ignore[method-assign]
    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", no_ephemeral)

    await send_confirmations(
        bot=bot,  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=_group_result(language="uk"),
        memory=memory,
        privacy=None,
        bot_username="mvsyukobot",
    )

    assert sink.answers == []
    assert bot.dms == [(7, "Зберегти це?\nfavorite: Mushishi")]
    memory.group_confirmation_notice.assert_not_called()
    memory.claim_group_confirmation_notice.assert_not_called()
    memory.relocate_prompt.assert_awaited_once()
    memory.bind_prompt.assert_awaited_once()


@pytest.mark.asyncio
async def test_group_confirmation_posts_one_ukrainian_notice_when_dm_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sink = _Sink(_message(chat=Chat(id=-100, type="supergroup", title="Café")))
    memory = _memory(language="uk")
    bot = _Bot(dm_ok=False)

    async def no_ephemeral(*_args, **_kwargs):
        return None

    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", no_ephemeral)

    await send_confirmations(
        bot=bot,  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=_group_result(language="uk"),
        memory=memory,
        privacy=None,
        bot_username="mvsyukobot",
    )

    memory.claim_group_confirmation_notice.assert_called_once_with(7)
    memory.group_confirmation_notice.assert_called_once_with("uk")
    assert sink.answers == [uk.MEMORY_GROUP_NOTICE]
    assert "Mushishi" not in sink.answers[0]
    assert "favorite" not in sink.answers[0]
    memory.bind_prompt.assert_not_awaited()
    assert memory.relocate_prompt.await_count == 2
    memory.relocate_prompt.assert_any_await(_prompt(language="uk", origin_chat_id=-100), 7)
    memory.relocate_prompt.assert_any_await(_prompt(language="uk", origin_chat_id=-100), -100, 0)


@pytest.mark.asyncio
async def test_second_group_confirmation_same_day_stays_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sink = _Sink(_message(chat=Chat(id=-100, type="supergroup", title="Café")))
    memory = _memory(language="uk")
    memory.claim_group_confirmation_notice.side_effect = [True, False]
    bot = _Bot(dm_ok=False)
    first = _prompt(language="uk", origin_chat_id=-100)
    second = ConfirmationPrompt(
        key="health_note",
        value="алергія",
        language="uk",
        origin_chat_id=-100,
        save_action_id="save:2",
        skip_action_id="skip:2",
    )

    async def no_ephemeral(*_args, **_kwargs):
        return None

    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", no_ephemeral)

    await send_confirmations(
        bot=bot,  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=_group_result(language="uk", prompts=(first, second)),
        memory=memory,
        privacy=None,
        bot_username="mvsyukobot",
    )

    assert sink.answers == [uk.MEMORY_GROUP_NOTICE]
    assert memory.claim_group_confirmation_notice.call_count == 2
    memory.bind_prompt.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_group_notice_releases_the_daily_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sink = _Sink(_message(chat=Chat(id=-100, type="supergroup", title="Café")))
    memory = _memory(language="uk")
    bot = _Bot(dm_ok=False)

    async def no_ephemeral(*_args, **_kwargs):
        return None

    async def fail_notice(*_args, **_kwargs):
        raise RuntimeError("group send failed")

    monkeypatch.setattr("yuko.telegram.presenters.send.try_ephemeral", no_ephemeral)
    monkeypatch.setattr("yuko.telegram.presenters.send.send_screen", fail_notice)

    await send_confirmations(
        bot=bot,  # type: ignore[arg-type]
        message=sink,  # type: ignore[arg-type]
        result=_group_result(language="uk"),
        memory=memory,
        privacy=None,
        bot_username="mvsyukobot",
    )

    memory.claim_group_confirmation_notice.assert_called_once_with(7)
    memory.release_group_confirmation_notice.assert_called_once_with(7)
    assert sink.answers == []
