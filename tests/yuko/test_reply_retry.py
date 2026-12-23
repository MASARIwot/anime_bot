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


def test_retry_callback_data_stays_within_telegram_limit() -> None:
    data = callback_data("abcdefghijk", "retry")
    assert len(data.encode("utf-8")) <= 64
