from typing import Any, Literal, TypedDict

from aiogram import Bot
from aiogram.types import Message

Intent = Literal["anime_search", "anime_airing", "web_search", "vision", "video", "none"]


class AgentState(TypedDict, total=False):
    # input
    message: Message
    bot: Bot
    bot_id: int
    user_id: int
    chat_id: int
    username: str
    app_config: Any

    # ingest / moderation / gating
    text: str
    nudge: str | None
    opted_out: bool
    should_reply: bool
    reply_trigger: str

    # recall
    chat_context: str
    facts: dict
    memories: list[str]
    reply_context: str

    # vibe
    vibe: str

    # routing / tools
    intent: Intent
    intent_query: str | None
    tool_context: str | None
    anime_context: str | None
    airing_shows: list[dict]
    vision_target: tuple[bytes, str] | None
    video_frames: list[bytes] | None

    # output
    response: dict
