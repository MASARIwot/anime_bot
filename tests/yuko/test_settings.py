from __future__ import annotations

import pytest

from yuko.settings import ConfigLoader, SettingsError, load_settings, normalize_database_url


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
    assert settings.chat_model == "gpt-6-luna"
    assert settings.classify_model == "gpt-6-luna"
    assert settings.translate_model == "gpt-6-luna"
    assert settings.embedding_model == "text-embedding-3-small"
    assert settings.database_url.startswith("postgresql+asyncpg://")


def test_feedback_chat_may_differ(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.setenv("FEEDBACK_CHAT_ID", "-9")
    settings = load_settings(_env_file=None)
    assert settings.feedback_chat_id == -9


def test_unset_classify_and_translate_default_to_luna(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.delenv("CLASSIFY_MODEL", raising=False)
    monkeypatch.delenv("TRANSLATE_MODEL", raising=False)
    settings = load_settings(_env_file=None)
    assert settings.classify_model == "gpt-6-luna"
    assert settings.translate_model == "gpt-6-luna"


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


def test_franchise_and_anilist_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.delenv("GENSHIN_API_BASE", raising=False)
    monkeypatch.delenv("GENSHIN_ASSET_BASE", raising=False)
    monkeypatch.delenv("WARHAMMER40K_API_BASE", raising=False)
    monkeypatch.delenv("STARRAIL_API_BASE", raising=False)
    monkeypatch.delenv("STARRAIL_ASSET_BASE", raising=False)
    monkeypatch.delenv("STEAM_STORE_BASE", raising=False)
    monkeypatch.delenv("ANILIST_API_URL", raising=False)
    monkeypatch.delenv("MIKAI_API_URL", raising=False)
    monkeypatch.delenv("MIKAI_PRIMARY_TEAM_ID", raising=False)
    monkeypatch.delenv("STOCK_API_URL", raising=False)
    config = ConfigLoader.from_environment(_env_file=None)
    assert config.genshin_api_base == "https://gi.yatta.moe/api/v2/en"
    assert config.genshin_asset_base == "https://gi.yatta.moe/assets/UI"
    assert config.warhammer40k_api_base == "https://wahapedia.ru/wh40k11ed"
    assert config.starrail_api_base == "https://sr.yatta.moe/api/v2/en"
    assert config.starrail_asset_base == "https://sr.yatta.moe/hsr/assets/UI"
    assert config.steam_store_base == "https://store.steampowered.com"
    assert config.anilist_api_url == "https://graphql.anilist.co"
    assert config.mikai_api_url == "https://api.mikai.me/public/v1"
    assert config.mikai_primary_team_id == 30
    assert config.mikai_primary_team_name == "Melvoice"
    assert "Melodic Voice" in config.mikai_primary_team_aliases
    assert config.stock_api_url == "http://api:8000"
    monkeypatch.setenv("GENSHIN_API_BASE", "https://genshin.example/api/")
    monkeypatch.setenv("GENSHIN_ASSET_BASE", "https://cdn.example/ui/")
    monkeypatch.setenv("WARHAMMER40K_API_BASE", "https://wahapedia.example/wh40k11ed/")
    monkeypatch.setenv("STARRAIL_API_BASE", "https://starrail.example/api/")
    monkeypatch.setenv("STARRAIL_ASSET_BASE", "https://cdn.example/hsr/")
    monkeypatch.setenv("STEAM_STORE_BASE", "https://store.example/")
    monkeypatch.setenv("ANILIST_API_URL", "https://anilist.example/graphql/")
    monkeypatch.setenv("STOCK_API_URL", "http://stock.example:8000/")
    config = ConfigLoader.from_environment(_env_file=None)
    assert config.genshin_api_base == "https://genshin.example/api"
    assert config.genshin_asset_base == "https://cdn.example/ui"
    assert config.warhammer40k_api_base == "https://wahapedia.example/wh40k11ed"
    assert config.starrail_api_base == "https://starrail.example/api"
    assert config.starrail_asset_base == "https://cdn.example/hsr"
    assert config.steam_store_base == "https://store.example"
    assert config.anilist_api_url == "https://anilist.example/graphql"
    assert config.stock_api_url == "http://stock.example:8000"


def test_config_loader_keeps_validated_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    config = ConfigLoader.from_environment(_env_file=None)
    assert config.bot_token == "token"
    assert config.admin_ids == [11, 22]
    assert config.feedback_chat_id == -2
    assert config.chat_model == "gpt-6-luna"
    assert config.classify_model == "gpt-6-luna"
    assert config.translate_model == "gpt-6-luna"
    assert config.database_url.startswith("postgresql+asyncpg://")
    assert config.sqlalchemy_url == config.database_url


def test_config_loader_rejects_missing_required_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    _base_env(monkeypatch)
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    with pytest.raises(SettingsError):
        ConfigLoader.from_environment(_env_file=None)
