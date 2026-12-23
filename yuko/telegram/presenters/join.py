"""Send a short Ukrainian join greeting and hint into the café."""

from __future__ import annotations

import html
import logging

from aiogram import Bot

from yuko.domain.cafe import JoinedPerson
from yuko.services.cafe_quiet import join_greeting_text

logger = logging.getLogger(__name__)


async def send_join_greeting(
    bot: Bot,
    *,
    chat_id: int,
    person: JoinedPerson,
    thread_id: int | None = None,
    language: str = "uk",
) -> bool:
    """Greet one human. The name is escaped; this is not a Support post."""
    text = join_greeting_text(html.escape(person.first_name, quote=False), language=language)
    kwargs: dict[str, int] = {}
    if thread_id:
        kwargs["message_thread_id"] = int(thread_id)
    try:
        await bot.send_message(chat_id, text, **kwargs)
        return True
    except Exception as exc:
        logger.info("Join greeting failed for chat %s: %s", chat_id, type(exc).__name__)
        return False
