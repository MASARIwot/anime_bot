from __future__ import annotations

import asyncio

import pytest
from pydantic_ai.models.function import FunctionModel

from tests.yuko.fakes import FakeReply
from tests.yuko.helpers import build_turns, turn
from yuko.agents.reply import PydanticReplyAgent
from yuko.domain.turn import ReplyDraft
from yuko.i18n import en, uk
from yuko.integrations.models import ModelClient
from tests.yuko.fakes import FakeSensitivity
from yuko.repositories.facts import PostgresFactRepository
from yuko.repositories.messages import PostgresMessageRepository
from yuko.repositories.pending_actions import PostgresPendingActionRepository
from yuko.repositories.users import PostgresUserRepository
from yuko.services.callbacks import CallbackService
from yuko.services.memory import MemoryService, callback_data
from yuko.services.privacy import PrivacyService
from yuko.settings import ConfigLoader


class FlakyReply(FakeReply):
    """Fail the first ``fail_times`` calls, then answer normally."""

    def __init__(self, *, fail_times: int = 1, error: Exception | None = None) -> None:
        super().__init__(draft=ReplyDraft(text="Ось коротка відповідь.", language="uk"))
        self.fail_times = fail_times
        self.error = error or RuntimeError("model down")

    async def generate(self, **kwargs) -> ReplyDraft:
        self.calls += 1
        self.last_user_text = str(kwargs.get("user_text") or "")
        self.last_system = str(kwargs.get("system") or "")
        self.last_images = tuple(kwargs.get("images") or ())
        self.last_image_mime = kwargs.get("image_mime")
        if self.fail_times > 0:
            self.fail_times -= 1
            raise self.error
        return self.draft


def _retry_button(result) -> str:
    assert result.screen is not None
    buttons = [button for row in result.screen.rows for button in row]
    assert len(buttons) == 1
    assert buttons[0].text == uk.RETRY_TURN
    assert buttons[0].callback_data
    return buttons[0].callback_data


def _callbacks(sessions, turns) -> CallbackService:
    pending = PostgresPendingActionRepository(sessions)
    users = PostgresUserRepository(sessions)
    memory = MemoryService(PostgresFactRepository(sessions), pending, FakeSensitivity())
    return CallbackService(
        pending,
        memory,
        PrivacyService(users),
        users,
        turns=turns,
    )


@pytest.mark.asyncio
async def test_private_model_failure_attaches_owner_retry_button(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, _intent, _vibe = await build_turns(
        sessions, reply=FakeReply(error=RuntimeError("model down"))
    )
    result = await turns.handle(turn(chat_type="private", chat_id=7, text="привіт"))
    assert result.kind == "fallback"
    assert result.messages[0].text == uk.FALLBACK
    data = _retry_button(result)
    token, verb = data.removeprefix("cb:").rsplit(":", 1)
    assert verb == "retry"
    action = await PostgresPendingActionRepository(sessions).get(token)
    assert action is not None
    assert action.kind == "reply_retry"
    assert action.owner_user_id == 7
    assert action.chat_id == 7


@pytest.mark.asyncio
async def test_deadline_failure_attaches_retry_button(
    sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hang(_messages, _info):
        await asyncio.sleep(3600)

    monkeypatch.setenv("MODEL_TIMEOUT_SECONDS", "0.05")
    monkeypatch.setenv("AGENT_DEADLINE_SECONDS", "0.1")
    models = ModelClient(ConfigLoader.from_environment(_env_file=None))
    monkeypatch.setattr(models, "model_for", lambda role, model_name=None: FunctionModel(hang))
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=PydanticReplyAgent(models))
    async with asyncio.timeout(5):
        result = await turns.handle(turn(chat_type="private", chat_id=7, text="привіт"))
    assert result.kind == "fallback"
    assert result.messages[0].text == uk.FALLBACK
    _retry_button(result)


@pytest.mark.asyncio
async def test_named_group_failure_attaches_retry_button(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, _reply, _intent, _vibe = await build_turns(
        sessions, reply=FakeReply(error=RuntimeError("model down"))
    )
    result = await turns.handle(turn(text="Юко, привіт"))
    assert result.kind == "fallback"
    _retry_button(result)


@pytest.mark.asyncio
async def test_unnamed_keyword_group_failure_stays_silent(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    turns, reply, _intent, _vibe = await build_turns(
        sessions, reply=FakeReply(error=RuntimeError("model down"))
    )
    result = await turns.handle(turn(text="які новини?"))
    assert reply.calls == 1
    assert result.kind == "silence"
    assert result.messages == ()
    assert result.screen is None
    stored = await PostgresMessageRepository(sessions).recent_in_thread(-100, 0)
    assert [row.role for row in stored] == ["user"]


@pytest.mark.asyncio
async def test_owner_retry_reruns_the_same_turn(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    reply = FlakyReply()
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    failed = await turns.handle(turn(chat_type="private", chat_id=7, text="привіт"))
    data = _retry_button(failed)
    outcome = await _callbacks(sessions, turns).handle(data, 7, chat_id=7)
    assert outcome.turn is not None
    assert outcome.turn.kind == "reply"
    assert outcome.turn.messages[0].text == "Ось коротка відповідь."
    assert reply.calls == 2
    stored = await PostgresMessageRepository(sessions).recent_in_thread(7, 0)
    assert [row.role for row in stored] == ["assistant", "user"]
    assert stored[0].content == "Ось коротка відповідь."
    assert stored[1].content == "привіт"


@pytest.mark.asyncio
async def test_retry_button_rejects_another_person(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    await users.upsert(user_id=8, first_name="Петро")
    reply = FlakyReply()
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    failed = await turns.handle(turn(text="Юко, привіт"))
    data = _retry_button(failed)
    denied = await _callbacks(sessions, turns).handle(data, 8, chat_id=-100)
    assert denied.alert is True
    assert denied.toast == uk.CALLBACK_NOT_YOURS
    assert denied.turn is None
    assert reply.calls == 1
    allowed = await _callbacks(sessions, turns).handle(data, 7, chat_id=-100)
    assert allowed.turn is not None
    assert allowed.turn.kind == "reply"
    assert reply.calls == 2


@pytest.mark.asyncio
async def test_english_retry_button_uses_english_label(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Olya")
    await users.set_preferred_language(7, "en")
    turns, _reply, _intent, _vibe = await build_turns(
        sessions, reply=FakeReply(error=RuntimeError("model down"))
    )
    result = await turns.handle(
        turn(chat_type="private", chat_id=7, text="hello", language_code="en")
    )
    assert result.kind == "fallback"
    assert result.messages[0].text == en.FALLBACK
    assert result.screen is not None
    assert result.screen.rows[0][0].text == en.RETRY_TURN


@pytest.mark.asyncio
async def test_photo_retry_reloads_the_same_image(sessions) -> None:
    users = PostgresUserRepository(sessions)
    await users.upsert(user_id=7, first_name="Оля")
    photo = b"cafe-photo-bytes"
    reply = FlakyReply()
    turns, _reply, _intent, _vibe = await build_turns(sessions, reply=reply)
    failed = await turns.handle(
        turn(
            chat_type="private",
            chat_id=7,
            text="що на фото?",
            media_kind="photo",
            media_marker="[photo]",
            media_bytes=photo,
            media_bytes_list=(photo,),
            media_mime="image/jpeg",
            media_file_id="AgAD-cafe-photo",
        )
    )
    assert reply.last_images == (photo,)
    data = _retry_button(failed)
    token = data.removeprefix("cb:").rsplit(":", 1)[0]
    action = await PostgresPendingActionRepository(sessions).get(token)
    assert action is not None
    stored = action.payload["request"]
    assert stored["media_file_id"] == "AgAD-cafe-photo"
    assert "media_bytes" not in stored
    assert "media_bytes_list" not in stored

    downloads: list[str] = []

    async def reload_media(request):
        downloads.append(request.media_file_id or "")
        from dataclasses import replace

        return replace(
            request,
            media_bytes=photo,
            media_bytes_list=(photo,),
            media_mime="image/jpeg",
        )

    outcome = await _callbacks(sessions, turns).handle(
        data, 7, chat_id=7, reload_media=reload_media
    )
    assert downloads == ["AgAD-cafe-photo"]
    assert outcome.turn is not None
    assert outcome.turn.kind == "reply"
    assert reply.calls == 2
    assert reply.last_images == (photo,)


@pytest.mark.asyncio
async def test_retry_reload_downloads_the_stored_telegram_photo() -> None:
    from io import BytesIO

    from aiogram.types import Chat, Message, PhotoSize, User

    from yuko.telegram.context import BotIdentity, apply_prepared_media, turn_request_from_message
    from yuko.telegram.media import prepare_media, reload_retry_media

    class FakeDownloadBot:
        def __init__(self, payload: bytes) -> None:
            self.payload = payload
            self.calls: list[str] = []

        async def download(self, file_id: str) -> BytesIO:
            self.calls.append(file_id)
            return BytesIO(self.payload)

    photo = b"reloaded-photo"
    bot = FakeDownloadBot(photo)
    message = Message(
        message_id=10,
        date=__import__("datetime").datetime(2026, 12, 23, 8, 0, 0),
        chat=Chat(id=7, type="private"),
        from_user=User(id=7, is_bot=False, first_name="Оля", language_code="uk"),
        caption="що на фото?",
        photo=[
            PhotoSize(file_id="small", file_unique_id="s", width=10, height=10, file_size=4),
            PhotoSize(file_id="large", file_unique_id="l", width=80, height=80, file_size=12),
        ],
    )
    request = apply_prepared_media(
        turn_request_from_message(message, bot=BotIdentity(id=99, username="yuko_bot")),
        await prepare_media(bot, message),
    )
    assert request.media_file_id == "large"
    from dataclasses import replace

    stripped = replace(request, media_bytes=None, media_bytes_list=())
    reloaded = await reload_retry_media(bot, stripped)
    assert bot.calls == ["large", "large"]
    assert reloaded.media_bytes == photo
    assert reloaded.media_bytes_list == (photo,)


def test_retry_callback_data_stays_within_telegram_limit() -> None:
    data = callback_data("abcdefghijk", "retry")
    assert len(data.encode("utf-8")) <= 64
