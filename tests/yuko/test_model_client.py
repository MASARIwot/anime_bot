from __future__ import annotations

import asyncio

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from yuko.integrations.models import (
    CHAT_MODEL_SETTINGS,
    DEFAULT_CHAT_REASONING_EFFORT,
    ModelClient,
    ModelRole,
)
from yuko.settings import ConfigLoader, SettingsError


def _base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "token")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql://yuko:yuko@localhost:5432/yuko_test")
    monkeypatch.setenv("ADMIN_IDS", "11,22")
    monkeypatch.setenv("MODERATION_CHAT_ID", "-1")
    monkeypatch.setenv("MAINTENANCE_CHAT_ID", "-2")
    monkeypatch.setenv("ALARM_CHAT_ID", "-3")
    monkeypatch.delenv("FEEDBACK_CHAT_ID", raising=False)
    monkeypatch.delenv("CHAT_MODEL", raising=False)
    monkeypatch.delenv("CLASSIFY_MODEL", raising=False)
    monkeypatch.delenv("TRANSLATE_MODEL", raising=False)
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    for key in ("MODEL_TIMEOUT_SECONDS", "MODEL_MAX_RETRIES", "AGENT_DEADLINE_SECONDS"):
        monkeypatch.delenv(key, raising=False)


async def _hang(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
    await asyncio.sleep(3600)
    raise AssertionError("unreachable")


async def _answer(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
    return ModelResponse(parts=[TextPart(content="ok")])


def _client_with(monkeypatch: pytest.MonkeyPatch, model: FunctionModel) -> ModelClient:
    client = ModelClient(ConfigLoader.from_environment(_env_file=None))
    monkeypatch.setattr(client, "model_for", lambda role, model_name=None: model)
    return client


def test_openai_client_uses_bounded_timeout_and_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    client = ModelClient(ConfigLoader.from_environment(_env_file=None))
    openai = client.model_for(ModelRole.CHAT).client
    assert openai.timeout == 25.0
    assert openai.max_retries == 1
    assert client.deadline_seconds == 45.0


def test_model_timeout_settings_override(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("MODEL_TIMEOUT_SECONDS", "12")
    monkeypatch.setenv("MODEL_MAX_RETRIES", "0")
    monkeypatch.setenv("AGENT_DEADLINE_SECONDS", "20")
    client = ModelClient(ConfigLoader.from_environment(_env_file=None))
    openai = client.model_for(ModelRole.CLASSIFY).client
    assert openai.timeout == 12.0
    assert openai.max_retries == 0
    assert client.deadline_seconds == 20.0


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("MODEL_TIMEOUT_SECONDS", "0"),
        ("MODEL_MAX_RETRIES", "-1"),
        ("MODEL_MAX_RETRIES", "10"),
        ("AGENT_DEADLINE_SECONDS", "10"),
    ],
)
def test_model_timeout_settings_reject_unsafe_values(
    monkeypatch: pytest.MonkeyPatch, key: str, value: str
) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv(key, value)
    with pytest.raises(SettingsError):
        ConfigLoader.from_environment(_env_file=None)


@pytest.mark.asyncio
async def test_run_raises_timeout_when_agent_outlives_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("MODEL_TIMEOUT_SECONDS", "0.05")
    monkeypatch.setenv("AGENT_DEADLINE_SECONDS", "0.05")
    client = _client_with(monkeypatch, FunctionModel(_hang))
    with pytest.raises(TimeoutError):
        await client.run(Agent(output_type=str), "hi", role=ModelRole.CHAT)


@pytest.mark.asyncio
async def test_run_returns_output_within_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    client = _client_with(monkeypatch, FunctionModel(_answer))
    result = await client.run(Agent(output_type=str), "hi", role=ModelRole.CLASSIFY)
    assert result.output == "ok"


def test_default_chat_reasoning_effort_is_fast() -> None:
    assert DEFAULT_CHAT_REASONING_EFFORT in {"none", "low"}
    assert CHAT_MODEL_SETTINGS["openai_reasoning_effort"] == DEFAULT_CHAT_REASONING_EFFORT
    assert CHAT_MODEL_SETTINGS["openai_reasoning_effort"] != "medium"
    assert CHAT_MODEL_SETTINGS["openai_reasoning_effort"] != "high"


def test_model_client_routes_roles_and_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    settings = ConfigLoader.from_environment(_env_file=None)
    client = ModelClient(settings)
    assert client.model_name_for(ModelRole.CHAT) == "gpt-6-luna"
    assert client.model_name_for(ModelRole.CLASSIFY) == "gpt-6-luna"
    assert client.model_name_for(ModelRole.TRANSLATE) == "gpt-6-luna"
    assert client.model_name_for(ModelRole.EMBEDDING) == "text-embedding-3-small"
    assert client.model_name_for(ModelRole.CHAT, "gpt-4.1") == "gpt-4.1"

    chat = client.model_for(ModelRole.CHAT)
    classify = client.model_for(ModelRole.CLASSIFY)
    translate = client.model_for(ModelRole.TRANSLATE)
    assert chat.model_name == "gpt-6-luna"
    assert chat.settings == CHAT_MODEL_SETTINGS
    assert chat.settings["openai_reasoning_effort"] == "none"
    assert classify.model_name == "gpt-6-luna"
    assert classify.settings == CHAT_MODEL_SETTINGS
    assert classify.settings["openai_reasoning_effort"] == "none"
    assert translate.model_name == "gpt-6-luna"
    assert translate.settings == CHAT_MODEL_SETTINGS
    assert translate.settings["openai_reasoning_effort"] == "none"
    assert client.model_for(ModelRole.CHAT) is chat
    assert classify is chat
    assert translate is chat
    stronger = client.model_for(ModelRole.CHAT, "gpt-4.1")
    assert stronger.model_name == "gpt-4.1"
    assert stronger.settings == CHAT_MODEL_SETTINGS
