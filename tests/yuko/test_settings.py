from __future__ import annotations

import pytest

from yuko.settings import SettingsError, load_settings, normalize_database_url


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


def test_settings_load_required_values(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    settings = load_settings(_env_file=None)
    assert settings.bot_token == "token"
    assert settings.admin_ids == [11, 22]
    assert settings.moderation_chat_id == -1
    assert settings.maintenance_chat_id == -2
    assert settings.alarm_chat_id == -3
    assert settings.feedback_chat_id == -2
    assert settings.chat_model == "gpt-4o-mini"
    assert settings.classify_model == "gpt-4o-mini"
    assert settings.translate_model == "gpt-4o-mini"
    assert settings.embedding_model == "text-embedding-3-small"
    assert settings.database_url.startswith("postgresql+asyncpg://")


def test_feedback_chat_may_differ(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("FEEDBACK_CHAT_ID", "-9")
    settings = load_settings(_env_file=None)
    assert settings.feedback_chat_id == -9


def test_classify_model_override(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("CLASSIFY_MODEL", "gpt-4.1-nano")
    settings = load_settings(_env_file=None)
    assert settings.classify_model == "gpt-4.1-nano"
    assert settings.translate_model == "gpt-4.1-nano"


@pytest.mark.parametrize(
    "missing",
    [
        "BOT_TOKEN",
        "OPENAI_API_KEY",
        "DATABASE_URL",
        "ADMIN_IDS",
        "MODERATION_CHAT_ID",
        "MAINTENANCE_CHAT_ID",
        "ALARM_CHAT_ID",
    ],
)
def test_missing_required_setting_fails(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    _base_env(monkeypatch)
    monkeypatch.delenv(missing, raising=False)
    with pytest.raises(SettingsError):
        load_settings(_env_file=None)


def test_sqlite_url_is_rejected() -> None:
    with pytest.raises(SettingsError):
        normalize_database_url("sqlite+aiosqlite:///tmp/test.db")
