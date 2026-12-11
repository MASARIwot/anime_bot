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

    chat_model: str = Field(default="gpt-4o-mini", alias="CHAT_MODEL")
    classify_model: str | None = Field(default=None, alias="CLASSIFY_MODEL")
    translate_model: str | None = Field(default=None, alias="TRANSLATE_MODEL")
    embedding_model: str = Field(default="text-embedding-3-small", alias="EMBEDDING_MODEL")

    db_pool_size: int = Field(default=5, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, alias="DB_MAX_OVERFLOW")
    sticker_catalog_override: str | None = Field(default=None, alias="STICKER_CATALOG_OVERRIDE")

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
