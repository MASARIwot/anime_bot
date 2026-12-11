from config import ConfigLoader, install_app_config, load_app_config


def test_live_config_loader_reads_environment_once(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "live-token")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-live")
    monkeypatch.setenv("ADMIN_IDS", "5,6")
    monkeypatch.setenv("FEEDBACK_CHAT_ID", "-11")
    monkeypatch.setenv("MODERATION_CHAT_ID", "-12")
    monkeypatch.setenv("HEALTHCHECK_HOST", "127.0.0.1")
    monkeypatch.setenv("PORT", "9090")

    loader = ConfigLoader()
    config = loader.load()
    assert config.bot_token == "live-token"
    assert config.openai_api_key == "sk-live"
    assert config.admin_ids == (5, 6)
    assert config.feedback_chat_id == -11
    assert config.moderation_chat_id == -12
    assert config.healthcheck_host == "127.0.0.1"
    assert config.healthcheck_port == 9090
    assert config.sticker_cooldown_seconds == 120
    assert "shy" in config.stickers
    assert loader.current() is config

    installed = install_app_config(config)
    assert installed is config
    loaded = load_app_config()
    assert loaded.bot_token == "live-token"


def test_live_config_keeps_previous_defaults(monkeypatch) -> None:
    monkeypatch.delenv("ADMIN_IDS", raising=False)
    monkeypatch.delenv("FEEDBACK_CHAT_ID", raising=False)
    monkeypatch.delenv("MODERATION_CHAT_ID", raising=False)
    monkeypatch.delenv("HEALTHCHECK_HOST", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    config = ConfigLoader().load()
    assert config.admin_ids == (277742269,)
    assert config.feedback_chat_id == -160257393
    assert config.moderation_chat_id == -5413452603
    assert config.healthcheck_host == "0.0.0.0"
    assert config.healthcheck_port == 8080
    assert config.bot_reply_cooldown_seconds == 30
    assert config.random_reply_chance == 0.07
