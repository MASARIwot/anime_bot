"""Set one free Telegram reaction. Paid reactions are never sent."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.types import ReactionTypeEmoji

from yuko.domain.cafe import ALLOWED_QUIET_REACTIONS, PAID_REACTION

logger = logging.getLogger(__name__)


async def set_quiet_reaction(
    bot: Bot,
    *,
    chat_id: int,
    message_id: int,
    emoji: str,
) -> bool:
    """Call setMessageReaction with a single free emoji. Returns True on success."""
    if message_id <= 0 or not emoji:
        return False
    if emoji == PAID_REACTION or emoji not in ALLOWED_QUIET_REACTIONS:
        logger.info("Skipped a disallowed café reaction")
        return False
    try:
        await bot.set_message_reaction(
            chat_id=chat_id,
            message_id=message_id,
            reaction=[ReactionTypeEmoji(emoji=emoji)],
            is_big=False,
        )
        return True
    except Exception as exc:
        logger.info("Quiet reaction failed for chat %s: %s", chat_id, type(exc).__name__)
        return False
