"""Validated process settings loaded from the environment."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class SettingsError(ValueError):
    """Raised when required settings are missing or invalid."""


def _parse_id_list(value: Any) -> list[int]:
    if isinstance(value, list):
        items = value
    elif isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    else:
        raise SettingsError("ADMIN_IDS must be a comma-separated list of integers")
    if not items:
        raise SettingsError("ADMIN_IDS must contain at least one Telegram user id")
    try:
        return [int(item) for item in items]
    except (TypeError, ValueError) as exc:
        raise SettingsError("ADMIN_IDS must be a comma-separated list of integers") from exc


def normalize_database_url(url: str) -> str:
    """Return a SQLAlchemy asyncpg URL. SQLite and other drivers are rejected."""
    raw = url.strip()
    if not raw:
        raise SettingsError("DATABASE_URL is required")
    if raw.startswith("sqlite"):
        raise SettingsError("DATABASE_URL must point at Postgres")
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql://") :]
    if not raw.startswith("postgresql+asyncpg://"):
        raise SettingsError("DATABASE_URL must use the postgresql or postgresql+asyncpg scheme")
    return raw


class Settings(BaseSettings):
    """One validated settings object. Required values fail construction when absent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    bot_token: str = Field(alias="BOT_TOKEN")
    openai_api_key: str = Field(alias="OPENAI_API_KEY")
    database_url: str = Field(alias="DATABASE_URL")
    admin_ids: Annotated[list[int], NoDecode] = Field(alias="ADMIN_IDS")
    moderation_chat_id: int = Field(alias="MODERATION_CHAT_ID")
    maintenance_chat_id: int = Field(alias="MAINTENANCE_CHAT_ID")
    alarm_chat_id: int = Field(alias="ALARM_CHAT_ID")
    feedback_chat_id: int | None = Field(default=None, alias="FEEDBACK_CHAT_ID")

    # GPT-6 Luna is the default for chat, classify, and translate. Empty classify/translate
    # still fall through to chat, then classify, so an override can stay independent.
    chat_model: str = Field(default="gpt-6-luna", alias="CHAT_MODEL")
    classify_model: str | None = Field(default="gpt-6-luna", alias="CLASSIFY_MODEL")
    translate_model: str | None = Field(default=None, alias="TRANSLATE_MODEL")
    embedding_model: str = Field(default="text-embedding-3-small", alias="EMBEDDING_MODEL")
    # Turns run under a per-chat lock, so a hung model call must not hold it for the
    # SDK default (600 s × retries). The agent deadline bounds a whole run, tools included.
    model_timeout_seconds: float = Field(default=25.0, gt=0, alias="MODEL_TIMEOUT_SECONDS")
    model_max_retries: int = Field(default=1, ge=0, le=3, alias="MODEL_MAX_RETRIES")
    agent_deadline_seconds: float = Field(default=45.0, gt=0, alias="AGENT_DEADLINE_SECONDS")

    db_pool_size: int = Field(default=5, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, alias="DB_MAX_OVERFLOW")
    sticker_catalog_override: str | None = Field(default=None, alias="STICKER_CATALOG_OVERRIDE")
    import_origin_chat_id: int | None = Field(default=None, alias="IMPORT_ORIGIN_CHAT_ID")
    import_source_path: str = Field(default="data/yuko.db", alias="IMPORT_SOURCE_PATH")
    genshin_api_base: str = Field(default="https://gi.yatta.moe/api/v2/en", alias="GENSHIN_API_BASE")
    genshin_asset_base: str = Field(
        default="https://gi.yatta.moe/assets/UI",
        alias="GENSHIN_ASSET_BASE",
    )
    warhammer40k_api_base: str = Field(
        default="https://wahapedia.ru/wh40k11ed",
        alias="WARHAMMER40K_API_BASE",
    )
    starrail_api_base: str = Field(
        default="https://sr.yatta.moe/api/v2/en",
        alias="STARRAIL_API_BASE",
    )
    starrail_asset_base: str = Field(
        default="https://sr.yatta.moe/hsr/assets/UI",
        alias="STARRAIL_ASSET_BASE",
    )
    anilist_api_url: str = Field(default="https://graphql.anilist.co", alias="ANILIST_API_URL")
    mikai_api_url: str = Field(
        default="https://api.mikai.me/public/v1", alias="MIKAI_API_URL"
    )
    mikai_api_key: str | None = Field(default=None, alias="MIKAI_API_KEY")
    # Melvoice is the Mikai catalog name of the team also called Melodic Voice.
    mikai_primary_team_id: int = Field(default=30, alias="MIKAI_PRIMARY_TEAM_ID")
    mikai_primary_team_name: str = Field(default="Melvoice", alias="MIKAI_PRIMARY_TEAM_NAME")
    mikai_primary_team_aliases: str = Field(
        default="Melvoice,Melodic Voice,MelodicVoice,Мелвойс,Мелодік Войс",
        alias="MIKAI_PRIMARY_TEAM_ALIASES",
    )
    stock_api_url: str = Field(default="http://api:8000", alias="STOCK_API_URL")
    steam_store_base: str = Field(
        default="https://store.steampowered.com",
        alias="STEAM_STORE_BASE",
    )
    # Optional Telegraph account for public /docs and /capabilities (edit stable pages when paths set).
    telegraph_access_token: str | None = Field(default=None, alias="TELEGRAPH_ACCESS_TOKEN")
    telegraph_docs_path: str | None = Field(default=None, alias="TELEGRAPH_DOCS_PATH")
    telegraph_capabilities_path: str | None = Field(default=None, alias="TELEGRAPH_CAPABILITIES_PATH")
    telegraph_capabilities_en_path: str | None = Field(
        default=None, alias="TELEGRAPH_CAPABILITIES_EN_PATH"
    )
    telegraph_author_name: str = Field(default="Yuko", alias="TELEGRAPH_AUTHOR_NAME")
    telegraph_api_base: str = Field(
        default="https://api.telegra.ph",
        alias="TELEGRAPH_API_BASE",
    )

    @field_validator("bot_token", "openai_api_key", mode="before")
    @classmethod
    def _non_empty(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            raise SettingsError("required setting is empty")
        return value

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _admin_ids(cls, value: Any) -> list[int]:
        return _parse_id_list(value)

    @field_validator("database_url", mode="before")
    @classmethod
    def _database_url(cls, value: Any) -> str:
        if value is None:
            raise SettingsError("DATABASE_URL is required")
        return normalize_database_url(str(value))

    @field_validator("sticker_catalog_override", mode="before")
    @classmethod
    def _optional_path(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @field_validator(
        "telegraph_access_token",
        "telegraph_docs_path",
        "telegraph_capabilities_path",
        "telegraph_capabilities_en_path",
        mode="before",
    )
    @classmethod
    def _optional_telegraph(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return str(value).strip()

    @field_validator("import_origin_chat_id", mode="before")
    @classmethod
    def _optional_origin(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @field_validator("import_source_path", mode="before")
    @classmethod
    def _source_path(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "data/yuko.db"
        return str(value).strip()

    @field_validator("genshin_api_base", mode="before")
    @classmethod
    def _genshin_base(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://gi.yatta.moe/api/v2/en"
        return str(value).strip().rstrip("/")

    @field_validator("genshin_asset_base", mode="before")
    @classmethod
    def _genshin_assets(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://gi.yatta.moe/assets/UI"
        return str(value).strip().rstrip("/")

    @field_validator("warhammer40k_api_base", mode="before")
    @classmethod
    def _warhammer40k_base(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://wahapedia.ru/wh40k11ed"
        return str(value).strip().rstrip("/")

    @field_validator("starrail_api_base", mode="before")
    @classmethod
    def _starrail_base(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://sr.yatta.moe/api/v2/en"
        return str(value).strip().rstrip("/")

    @field_validator("starrail_asset_base", mode="before")
    @classmethod
    def _starrail_assets(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://sr.yatta.moe/hsr/assets/UI"
        return str(value).strip().rstrip("/")

    @field_validator("steam_store_base", mode="before")
    @classmethod
    def _steam_store_base(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://store.steampowered.com"
        return str(value).strip().rstrip("/")

    @field_validator("anilist_api_url", mode="before")
    @classmethod
    def _anilist_url(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://graphql.anilist.co"
        return str(value).strip().rstrip("/")

    @field_validator("mikai_api_url", mode="before")
    @classmethod
    def _mikai_url(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://api.mikai.me/public/v1"
        return str(value).strip().rstrip("/")

    @field_validator("mikai_api_key", mode="before")
    @classmethod
    def _mikai_key(cls, value: Any) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return str(value).strip()

    @field_validator("mikai_primary_team_name", mode="before")
    @classmethod
    def _mikai_team_name(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "Melvoice"
        return str(value).strip()

    @field_validator("stock_api_url", mode="before")
    @classmethod
    def _stock_api_url(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "http://api:8000"
        return str(value).strip().rstrip("/")

    @field_validator("feedback_chat_id", mode="before")
    @classmethod
    def _optional_chat(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value

    @model_validator(mode="after")
    def _defaults(self) -> Settings:
        if self.feedback_chat_id is None:
            self.feedback_chat_id = self.maintenance_chat_id
        if not self.classify_model:
            self.classify_model = self.chat_model
        if not self.translate_model:
            self.translate_model = self.classify_model
        if self.agent_deadline_seconds < self.model_timeout_seconds:
            raise SettingsError("AGENT_DEADLINE_SECONDS must be at least MODEL_TIMEOUT_SECONDS")
        return self

    @property
    def sqlalchemy_url(self) -> str:
        return self.database_url


def load_settings(**overrides: Any) -> Settings:
    """Load settings from the environment. Missing required values raise."""
    try:
        return Settings(**overrides)
    except SettingsError:
        raise
    except Exception as exc:
        raise SettingsError(str(exc)) from exc


class ConfigLoader:
    """One runtime configuration object, constructed at startup and injected.

    Environment reads and validation stay inside this loader. Application
    code asks the loader for values instead of reading the environment.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @classmethod
    def from_environment(cls, **overrides: Any) -> ConfigLoader:
        return cls(load_settings(**overrides))

    @property
    def bot_token(self) -> str:
        return self._settings.bot_token

    @property
    def openai_api_key(self) -> str:
        return self._settings.openai_api_key

    @property
    def database_url(self) -> str:
        return self._settings.database_url

    @property
    def sqlalchemy_url(self) -> str:
        return self._settings.sqlalchemy_url

    @property
    def admin_ids(self) -> list[int]:
        return list(self._settings.admin_ids)

    @property
    def moderation_chat_id(self) -> int:
        return self._settings.moderation_chat_id

    @property
    def maintenance_chat_id(self) -> int:
        return self._settings.maintenance_chat_id

    @property
    def alarm_chat_id(self) -> int:
        return self._settings.alarm_chat_id

    @property
    def feedback_chat_id(self) -> int | None:
        return self._settings.feedback_chat_id

    @property
    def chat_model(self) -> str:
        return self._settings.chat_model

    @property
    def classify_model(self) -> str | None:
        return self._settings.classify_model

    @property
    def translate_model(self) -> str | None:
        return self._settings.translate_model

    @property
    def embedding_model(self) -> str:
        return self._settings.embedding_model

    @property
    def model_timeout_seconds(self) -> float:
        return self._settings.model_timeout_seconds

    @property
    def model_max_retries(self) -> int:
        return self._settings.model_max_retries

    @property
    def agent_deadline_seconds(self) -> float:
        return self._settings.agent_deadline_seconds

    @property
    def db_pool_size(self) -> int:
        return self._settings.db_pool_size

    @property
    def db_max_overflow(self) -> int:
        return self._settings.db_max_overflow

    @property
    def sticker_catalog_override(self) -> str | None:
        return self._settings.sticker_catalog_override

    @property
    def import_origin_chat_id(self) -> int | None:
        return self._settings.import_origin_chat_id

    @property
    def import_source_path(self) -> str:
        return self._settings.import_source_path

    @property
    def genshin_api_base(self) -> str:
        return self._settings.genshin_api_base

    @property
    def genshin_asset_base(self) -> str:
        return self._settings.genshin_asset_base

    @property
    def warhammer40k_api_base(self) -> str:
        return self._settings.warhammer40k_api_base

    @property
    def starrail_api_base(self) -> str:
        return self._settings.starrail_api_base

    @property
    def starrail_asset_base(self) -> str:
        return self._settings.starrail_asset_base

    @property
    def anilist_api_url(self) -> str:
        return self._settings.anilist_api_url

    @property
    def mikai_api_url(self) -> str:
        return self._settings.mikai_api_url

    @property
    def mikai_api_key(self) -> str | None:
        return self._settings.mikai_api_key

    @property
    def mikai_primary_team_id(self) -> int:
        return self._settings.mikai_primary_team_id

    @property
    def mikai_primary_team_name(self) -> str:
        return self._settings.mikai_primary_team_name

    @property
    def mikai_primary_team_aliases(self) -> tuple[str, ...]:
        return tuple(
            part.strip()
            for part in self._settings.mikai_primary_team_aliases.split(",")
            if part.strip()
        )

    @property
    def stock_api_url(self) -> str:
        return self._settings.stock_api_url

    @property
    def steam_store_base(self) -> str:
        return self._settings.steam_store_base

    @property
    def telegraph_access_token(self) -> str | None:
        return self._settings.telegraph_access_token

    @property
    def telegraph_docs_path(self) -> str | None:
        return self._settings.telegraph_docs_path

    @property
    def telegraph_capabilities_path(self) -> str | None:
        return self._settings.telegraph_capabilities_path

    @property
    def telegraph_capabilities_en_path(self) -> str | None:
        return self._settings.telegraph_capabilities_en_path

    @property
    def telegraph_author_name(self) -> str:
        return self._settings.telegraph_author_name

    @property
    def telegraph_api_base(self) -> str:
        return self._settings.telegraph_api_base
