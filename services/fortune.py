import hashlib
from services.memory import load_facts, load_history


_THEME_KEYWORDS = {
    "anime": ["аніме", "anime", "сері", "манга", "episode", "watch", "дроп"],
    "coffee": ["кав", "coffee", "латте", "matcha", "матча", "меню", "нап"],
    "news": ["новин", "news", "світ", "world", "погугл", "search", "google"],
}


_OPENERS = [
    "Слухай,",
    "Окей,",
    "Чесно,",
    "Моя бариста-інтуїція каже:",
    "По вайбу відчуваю,",
]


_ENDINGS = [
    "Тримайся цього вайбу 🌸",
    "Якщо хочеш, розвинемо тему далі.",
    "Я з тобою на цій хвилі.",
    "Мені такий настрій подобається.",
]


def _pick(options: list[str], seed: str) -> str:
    if not options:
        return ""
    idx = int(hashlib.sha1(seed.encode("utf-8")).hexdigest(), 16) % len(options)
    return options[idx]


def _detect_theme(text: str) -> str:
    lower = (text or "").lower()
    for theme, keywords in _THEME_KEYWORDS.items():
        if any(k in lower for k in keywords):
            return theme
    return "general"


def _extract_personal_bits(user_id: int) -> tuple[str | None, str | None]:
    facts = load_facts(user_id)
    favorite_anime = None
    usual_drink = None

    for key, value in facts.items():
        k = str(key).lower()
        v = str(value).strip()
        if not favorite_anime and any(x in k for x in ["anime", "анім", "улюб"]):
            favorite_anime = v
        if not usual_drink and any(x in k for x in ["drink", "кава", "нап", "латте", "матча"]):
            usual_drink = v

    # Lightweight fallback from recent history if no facts exist yet.
    if not favorite_anime or not usual_drink:
        history = load_history(user_id)
        recent_user_msgs = [h.get("content", "") for h in history if h.get("role") == "user"][-6:]
        merged = " ".join(recent_user_msgs).lower()
        if not favorite_anime and any(k in merged for k in ["титан", "demon slayer", "naruto", "one piece"]):
            favorite_anime = "твоє улюблене аніме"
        if not usual_drink and any(k in merged for k in ["матча", "латте", "v60", "кава", "coffee"]):
            usual_drink = "твій улюблений напій"

    return favorite_anime, usual_drink


def generate_fortune(user_id: int, message_text: str = "") -> str:
    """Generate a personality line using user context instead of pure random."""
    theme = _detect_theme(message_text)
    favorite_anime, usual_drink = _extract_personal_bits(user_id)

    seed_base = f"{user_id}:{message_text.strip().lower()}:{theme}"
    opener = _pick(_OPENERS, seed_base + ":opener")
    ending = _pick(_ENDINGS, seed_base + ":ending")

    if theme == "anime":
        anime_hint = f" Особливо якщо говоримо про {favorite_anime}." if favorite_anime else ""
        core = "сьогодні явно день для хорошого аніме-марафону." + anime_hint
    elif theme == "coffee":
        drink_hint = f" Думаю, {usual_drink} зараз зайшов би ідеально." if usual_drink else ""
        core = "тут вирішує правильний напій і спокійний темп." + drink_hint
    elif theme == "news":
        core = "краще триматися фактів і свіжих джерел, без фантазій."
    else:
        core = "твій настрій звучить як запрошення на теплу розмову без пафосу."

    return f"{opener} {core} {ending}".strip()
