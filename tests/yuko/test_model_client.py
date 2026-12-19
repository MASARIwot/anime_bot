from __future__ import annotations

import pytest

from yuko.integrations.models import (
    CHAT_MODEL_SETTINGS,
    DEFAULT_CHAT_REASONING_EFFORT,
    ModelClient,
    ModelRole,
)
from yuko.settings import ConfigLoader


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
