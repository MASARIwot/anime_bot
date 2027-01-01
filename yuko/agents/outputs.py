"""Validated model outputs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class VibeOutput(BaseModel):
    vibe: Literal["excited", "chill", "sad", "chaotic", "serious", "playful"] = "chill"


class IntentOutput(BaseModel):
    intent: Literal[
        "anime_search",
        "anime_airing",
        "anime_team",
        "game_search",
        "steam_search",
        "steam_news",
        "stock",
        "entity_lookup",
        "web_search",
        "vision",
        "video",
        "watch_create",
        "poll_create",
        "none",
    ] = "none"
    query: str | None = None
    ambiguous: bool = False


class RememberItem(BaseModel):
    key: str
    value: str
    sensitivity: Literal["ordinary", "sensitive", "uncertain"] | None = None


class ReplyOutput(BaseModel):
    text: str = ""
    sticker: str | None = None
    remember: list[RememberItem] = Field(default_factory=list)
    anime_image: str | None = None
    language: Literal["uk", "en"] = "uk"


class SensitivityOutput(BaseModel):
    sensitivity: Literal["ordinary", "sensitive", "uncertain"] = "uncertain"
    reason: str = ""


class ResearchOutput(BaseModel):
    title: str = ""
    findings: str = ""
    sources: list[str] = Field(default_factory=list)
    language: Literal["uk", "en"] = "uk"
    changed: bool = True


class PollDraftOutput(BaseModel):
    question: str = ""
    options: list[str] = Field(default_factory=list)


class TriageOutput(BaseModel):
    verdict: Literal["toxic", "spam", "offtopic", "fine"] = "fine"
    severity: Literal["high", "medium", "low"] = "low"
    summary: str = ""
    suggested_action: Literal["warn", "add_to_blocklist", "dismiss", "delete"] = "dismiss"
    keyword: str | None = None
