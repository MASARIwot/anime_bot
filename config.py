"""Live-bot configuration. Environment reads happen only in the loader."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


def _parse_ids(env_value: str | None, default: list[int]) -> list[int]:
    if not env_value:
        return default
    return [int(part) for part in env_value.split(",") if part.strip()]


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Runtime configuration for the current bot process."""

    bot_token: str | None
    openai_api_key: str | None
    healthcheck_host: str
    healthcheck_port: int
    admin_ids: tuple[int, ...]
    feedback_chat_id: int
    moderation_chat_id: int
    stickers: dict[str, str]
    sticker_cooldown_seconds: int
    bot_reply_cooldown_seconds: int
    random_reply_chance: float


# Legacy flat map — prefer yuko/data/stickers.json for the rewrite.
# file_ids below are TEST-bot scoped (Yuko_chan); refresh per bot if needed.
_STICKERS = {
    "greeting": "CAACAgIAAxUAAWsjIbpjmLsAARdKk07pHSj-w-XOYwACHTAAAv8z0EvQRZDqqozymj0E",
    "sad": "CAACAgIAAxUAAWsjIbon7qfEsnLzTWowODnit1n-AAKKCAACA_tHAhJzMmlr2FQwPQQ",
    "shy": "CAACAgIAAxkDAAICIGsi9_KnkhVUks5myD6UF2eXeZg2AAKOCAACA_tHAvg8Gl6pGxYbPQQ",
    "scared": "CAACAgIAAxUAAWsjIbqv0_XcZ0TqI76rDOgUIgtYAAK6QAACkKoJSdXO0KWIrOIFPQQ",
    "kso": "CAACAgIAAxUAAWsjIbpOJ1u5zs_w2S-Ui2CVX79KAAKQCAACA_tHAkzi8dg79gjhPQQ",
    "happy": "CAACAgIAAxkDAAICFmsi98zyrrW7Tb3OjMj-02v3cnVZAAKMCAACA_tHAnQcCkrTfdkxPQQ",
    "celebrate": "CAACAgIAAxUAAWsjIbpWUsphvIwnNDNy88FzS6ZDAALqPwACXLYJS1Prdf4Y-Yk8PQQ",
    "tease": "CAACAgIAAxUAAWsjIborJVJvPpdtQ_kfyOi1j46QAAJ8MAAC7eW4S4fWirSigAcGPQQ",
    "warn-light": "CAACAgIAAxUAAWsjIbqLMt6bNrb_d0n0RWzNOFIxAAKsNAACqUppSUDOBYe9nw8BPQQ",
    "confused": "CAACAgIAAxUAAWsjIbrwT6pv277DZ7ZWmQekE7j3AALyCAACA_tHArjE4OwLz-jdPQQ",
}


class ConfigLoader:
    """Loads live-bot configuration once and exposes the installed object."""

    def __init__(self) -> None:
        self._config: AppConfig | None = None

    def load(self) -> AppConfig:
        load_dotenv()
        self._config = AppConfig(
            bot_token=os.getenv("BOT_TOKEN"),
            openai_api_key=os.getenv("OPENAI_API_KEY"),
            healthcheck_host=os.getenv("HEALTHCHECK_HOST", "0.0.0.0"),
            healthcheck_port=int(os.getenv("PORT", "8080")),
            admin_ids=tuple(_parse_ids(os.getenv("ADMIN_IDS"), [277742269])),
            feedback_chat_id=int(os.getenv("FEEDBACK_CHAT_ID", "-160257393")),
            moderation_chat_id=int(os.getenv("MODERATION_CHAT_ID", "-5413452603")),
            stickers=dict(_STICKERS),
            sticker_cooldown_seconds=120,
            bot_reply_cooldown_seconds=30,
            random_reply_chance=0.07,
        )
        return self._config

    def install(self, config: AppConfig) -> AppConfig:
        self._config = config
        return config

    def current(self) -> AppConfig:
        if self._config is None:
            return self.load()
        return self._config


loader = ConfigLoader()


def load_app_config() -> AppConfig:
    """Construct configuration once for process startup."""
    return loader.load()


def install_app_config(config: AppConfig) -> AppConfig:
    return loader.install(config)


def current_config() -> AppConfig:
    return loader.current()


_openai_client = None
_openai_key: str | None = None


def openai_client():
    """Return the process OpenAI client built from the loaded configuration."""
    from openai import AsyncOpenAI

    global _openai_client, _openai_key
    key = current_config().openai_api_key
    if _openai_client is None or _openai_key != key:
        _openai_client = AsyncOpenAI(api_key=key)
        _openai_key = key
    return _openai_client
