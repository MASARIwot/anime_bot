"""Group watch and /tasks callbacks must stay ephemeral after the first screen."""

from __future__ import annotations

from datetime import datetime

import pytest
from aiogram.types import CallbackQuery, Chat, Message, User

from tests.yuko.helpers import turn
from tests.yuko.test_watch_tasks import FakeAnimeMany, _callbacks, _service, _tokens
from yuko.repositories.users import PostgresUserRepository
from yuko.telegram.context import BotIdentity
from yuko.telegram.handlers.callbacks import handle_callback


def _ephemeral_message(*, chat_id: int = -100, ephemeral_id: int = 501) -> Message:
    return Message(
        message_id=0,
        date=datetime(2026, 12, 19, 15, 48, 0),
        chat=Chat(id=chat_id, type="supergroup", title="Кафе"),
        from_user=User(id=99, is_bot=True, first_name="Юко"),
        receiver_user=User(id=7, is_bot=False, first_name="Оля", language_code="en"),
        ephemeral_message_id=ephemeral_id,
        text="Назва неоднозначна",
    )


class FakeBot:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self._next_ephemeral = 700

    async def __call__(self, method, request_timeout=None):
        name = type(method).__name__
        if name == "AnswerCallbackQuery":
            return True
        if name == "EditMessageText":
            raise RuntimeError("ephemeral messages cannot use editMessageText")
        if name == "SendMessage":
            params = getattr(method, "ephemeral_message_parameters", None)
            if params is None:
                self.calls.append(("public", method.chat_id, method.text))
                return Message(
                    message_id=88,
                    date=datetime(2026, 12, 19, 15, 49, 0),
                    chat=Chat(id=method.chat_id, type="supergroup", title="Кафе"),
                    text=method.text,
                )
            return await self.send_message(
                method.chat_id,
                method.text,
                ephemeral_message_parameters=params,
            )
        return True

    async def edit_ephemeral_message_text(
        self,
        chat_id,
        receiver_user_id,
        ephemeral_message_id,
        text=None,
        parse_mode=None,
        entities=None,
        link_preview_options=None,
        reply_markup=None,
        rich_message=None,
    ) -> bool:
        self.calls.append(
            ("edit_ephemeral", chat_id, receiver_user_id, ephemeral_message_id, text)
        )
        return True

    async def send_message(self, chat_id, text, **kwargs):
        params = kwargs.get("ephemeral_message_parameters")
        if params is None:
            self.calls.append(("public", chat_id, text))
            return Message(
                message_id=88,
                date=datetime(2026, 12, 19, 15, 49, 0),
                chat=Chat(id=chat_id, type="supergroup", title="Кафе"),
                text=text,
            )
        self.calls.append(("send_ephemeral", chat_id, params.receiver_user_id, text))
        self._next_ephemeral += 1
        return Message(
            message_id=0,
            date=datetime(2026, 12, 19, 15, 49, 0),
            chat=Chat(id=chat_id, type="supergroup", title="Кафе"),
            from_user=User(id=99, is_bot=True, first_name="Юко"),
            ephemeral_message_id=self._next_ephemeral,
            text=text,
        )

    async def delete_ephemeral_message(self, chat_id, receiver_user_id, ephemeral_message_id) -> bool:
        self.calls.append(("delete_ephemeral", chat_id, receiver_user_id, ephemeral_message_id))
        return True

    async def delete_message(self, chat_id, message_id) -> bool:
        self.calls.append(("delete_public", chat_id, message_id))
        return True


def _query(data: str, message: Message) -> CallbackQuery:
    return CallbackQuery(
        id="cb-1",
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="en"),
        chat_instance="cafe",
        message=message,
        data=data,
    )


def _callback_data(screen, verb: str) -> str:
    for token, found in _tokens(screen):
        if found == verb:
            return f"cb:{token}:{verb}"
    raise AssertionError(f"no button for {verb}")


async def _deliver(bot: FakeBot, callbacks, service, data: str, ephemeral_id: int = 501) -> None:
    await handle_callback(
        _query(data, _ephemeral_message(ephemeral_id=ephemeral_id)),
        bot,  # type: ignore[arg-type]
        callbacks,
        BotIdentity(id=99, username="yuko_bot"),
        watch=service,
    )


@pytest.mark.asyncio
async def test_watch_callback_after_candidate_stays_ephemeral(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    anime = FakeAnimeMany(
        [{"title": "Sousou no Frieren"}, {"title": "Frieren: Beyond Journey's End"}]
    )
    service, watches, _research, _sender = _service(sessions, anime=anime)
    callbacks = _callbacks(sessions, users, service)
    started = await service.start(
        turn(
            chat_type="supergroup",
            chat_id=-100,
            user_id=7,
            text="Юко, стеж за Frieren",
            language_code="en",
        ),
        query="Frieren",
        ambiguous=True,
        language="uk",
    )
    assert started.watch_prompt is not None
    bot = FakeBot()
    await _deliver(bot, callbacks, service, _callback_data(started.watch_prompt.screen, "pick"))
    edits = [call for call in bot.calls if call[0] == "edit_ephemeral"]
    assert edits
    assert "Як часто перевіряти?" in edits[0][4]
    force = [call for call in bot.calls if call[0] == "send_ephemeral"]
    assert force
    assert force[0][2] == 7

    week = next(
        action
        for action in await service._pending.list_open_for_owner(7, kind="watch_schedule")
        if not action.payload.get("reply")
    )
    await _deliver(bot, callbacks, service, f"cb:{week.id}:week")
    edits = [call for call in bot.calls if call[0] == "edit_ephemeral"]
    assert any("Підтверди стеження." in (call[4] or "") for call in edits)

    confirm = (await service._pending.list_open_for_owner(7, kind="watch_confirm"))[0]
    await _deliver(bot, callbacks, service, f"cb:{confirm.id}:yes")
    edits = [call for call in bot.calls if call[0] == "edit_ephemeral"]
    assert any("Стеження збережено." in (call[4] or "") for call in edits)
    public_watch_screens = [
        call
        for call in bot.calls
        if call[0] == "public" and call[2] and "Завдання збережено." not in call[2]
    ]
    assert public_watch_screens == []
    stored = (await watches.list_for_owner(7))[0]
    assert stored.status == "active"


@pytest.mark.asyncio
async def test_tasks_callback_stays_ephemeral(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля", language_code="en")
    service, watches, _research, _sender = _service(sessions)
    await watches.create(
        owner_user_id=7,
        chat_id=7,
        origin_chat_id=-100,
        origin="group",
        visibility="private",
        raw_request="стеж за Frieren",
        status="active",
        cadence="weekly",
        subject="Sousou no Frieren",
        subject_kind="anime",
        query="Sousou no Frieren",
    )
    screen = await service.tasks_screen(user_id=7, chat_id=-100, thread_id=0, language="uk")
    callbacks = _callbacks(sessions, users, service)
    bot = FakeBot()
    await handle_callback(
        _query(_callback_data(screen, "pause"), _ephemeral_message(ephemeral_id=808)),
        bot,  # type: ignore[arg-type]
        callbacks,
        BotIdentity(id=99, username="yuko_bot"),
        watch=service,
    )
    edits = [call for call in bot.calls if call[0] == "edit_ephemeral"]
    assert edits
    assert "Твої завдання стеження" in edits[0][4]
    assert "на паузі" in edits[0][4]
    assert not any(call[0] == "public" for call in bot.calls)
