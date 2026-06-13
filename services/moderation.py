from datetime import datetime, timedelta
from services.llm import ask_hana

# {user_id: last_nudge_time}
_last_nudge: dict[int, datetime] = {}
NUDGE_COOLDOWN_MINUTES = 30

TOXIC_KEYWORDS = [
    # English
    "idiot", "stupid", "shut up", "hate you", "kill", "trash", "moron",
    "dumbass", "loser", "screw you", "go to hell", "retard", "freak",
    # Ukrainian — insults
    "ідіот", "ідіотка", "тупий", "тупа", "тупак", "тупиця",
    "заткнись", "заткни пащу", "ненавиджу тебе",
    "мотлох", "дебіл", "дебілка", "дура", "дурень", "дурило",
    "кретин", "кретинка", "придурок", "придурка",
    "мудак", "мудачка", "йобаний", "йобана",
    "скотина", "скот", "тварюка", "виродок",
    "лузер", "невдаха", "нікчема",
    "заткнися", "відвали", "іди нахуй", "пішов нахуй", "пішла нахуй",
    "іди до біса", "іди на хрін",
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
        return f"гей {username}, давай без цього, добре? 🙏"
    return None
