from datetime import datetime, timedelta
from services.llm import ask_hana

# {user_id: last_nudge_time}
_last_nudge: dict[int, datetime] = {}
NUDGE_COOLDOWN_MINUTES = 30

TOXIC_KEYWORDS = [
    "idiot", "stupid", "shut up", "hate you", "kill", "trash",
]


def is_toxic(text: str) -> bool:
    lower = text.lower()
    return any(kw in lower for kw in TOXIC_KEYWORDS)


def can_nudge(user_id: int) -> bool:
    last = _last_nudge.get(user_id)
    if not last or datetime.now() - last > timedelta(minutes=NUDGE_COOLDOWN_MINUTES):
        _last_nudge[user_id] = datetime.now()
        return True
    return False


async def get_moderation_nudge(text: str, username: str) -> str | None:
    """Returns a soft public nudge string or None."""
    if is_toxic(text):
        return f"hey {username}, let's keep it chill in here yeah? 🙏"
    return None
