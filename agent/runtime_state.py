"""In-memory, per-process runtime trackers that don't need DB persistence
(sticker/reply cooldowns, bot's own message snippets for reply-threading)."""

from datetime import datetime, timedelta

_last_sticker: dict[int, datetime] = {}
_last_reply: dict[int, datetime] = {}
_bot_messages: dict[int, str] = {}


def can_send_sticker(chat_id: int, cooldown_seconds: int) -> bool:
    last = _last_sticker.get(chat_id)
    if not last or datetime.now() - last > timedelta(seconds=cooldown_seconds):
        _last_sticker[chat_id] = datetime.now()
        return True
    return False


def mark_reply(chat_id: int) -> None:
    _last_reply[chat_id] = datetime.now()


def last_reply_within(chat_id: int, cooldown_seconds: int) -> bool:
    last = _last_reply.get(chat_id)
    return bool(last and datetime.now() - last <= timedelta(seconds=cooldown_seconds))


def remember_bot_message(message_id: int, snippet: str) -> None:
    _bot_messages[message_id] = snippet


def get_bot_message_context(message_id: int) -> str:
    return _bot_messages.get(message_id, "")
