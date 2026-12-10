"""Pure text/message-shape helpers (no bot or network calls) ported from the
former handlers/messages.py trigger and intent-detection logic."""

from aiogram.types import Message

TRIGGER_KEYWORDS = [
    # Ukrainian
    "аніме",
    "дивитись",
    "серія",
    "серіал",
    "манга",
    "рекомендуй",
    "порадь",
    "каву",
    "меню",
    "напій",
    "замовити",
    "чай",
    "що взяти",
    "що випити",
    "вже подивився",
    "вже подивилась",
    "дропнув",
    "дропнула",
    "10 з 10",
    "шедевр",
    "мотлох",
    # English fallback
    "anime",
    "watch",
    "episode",
    "manga",
    "recommend",
    "coffee",
    "menu",
    "drink",
    "order",
    "tea",
    "anyone seen",
    "just finished",
    "dropped",
    "10/10",
    "mid",
    "google",
    "search",
    "news",
    "latest",
    "гугл",
    "пошукай",
    "новини",
]

ANIME_IMAGE_KEYWORDS = [
    "аніме",
    "anime",
    "манга",
    "manga",
    "сері",
    "епізод",
    "episode",
    "дивит",
    "watch",
    "season",
    "сезон",
    "дроп",
    "recommend anime",
]

NAME_ONLY_PATTERNS = {
    "юко",
    "yuko",
    "yoko",
    "youko",
    "юка",
    "йоко",
    "привіт юко",
    "юко привіт",
    "hi yuko",
    "hey yuko",
    "hello yuko",
}

# Substrings checked against the whole message (not just exact pings) to decide
# whether Yuko is being addressed by name, tolerant of common misspellings.
NAME_TRIGGER_KEYWORDS = [
    "yuko",
    "юко",
    "yoko",
    "youko",
    "юка",
    "йоко",
]

VISION_INTENT_KEYWORDS = [
    "що на фото",
    "що на фотці",
    "що це на фото",
    "опиши фото",
    "опиши картинку",
    "що на картинці",
    "що тут зображено",
    "що це",
    "що думаєш про це фото",
    "what is in this image",
    "what is in this photo",
    "describe the image",
    "describe this photo",
]

VISION_REPLY_FOLLOWUPS = [
    "що скажеш",
    "як тобі",
    "що думаєш",
    "ну як",
    "і що це",
    "що це",
    "what do you think",
    "how is it",
    "what is this",
    "what do you see",
]

_QUESTION_MARKERS = [
    "?",
    "що",
    "what",
    "це",
    "this",
    "photo",
    "image",
    "картин",
    "фото",
]


def _media_marker(message: Message) -> str:
    """Return a short media marker for non-text payloads."""
    if message.photo:
        return "[photo]"
    if message.video:
        return "[video]"
    if message.animation:
        return "[animation]"
    if message.document:
        return "[document]"
    if message.audio:
        return "[audio]"
    if message.voice:
        return "[voice message]"
    if message.sticker:
        return "[sticker]"
    return ""


def extract_message_text(message: Message) -> str:
    """Return best-effort text for normal, captioned and forwarded messages."""
    base_text = (message.text or message.caption or "").strip()
    marker = _media_marker(message)

    if marker and base_text:
        base_text = f"{marker} {base_text}"
    elif marker and not base_text:
        base_text = marker
    elif not base_text:
        return ""

    # If message was forwarded, include a compact marker so LLM can reason about references like
    # "what do you think about this?" right after a forward.
    if getattr(message, "forward_origin", None):
        origin = message.forward_origin
        origin_label = "Forwarded"

        # Build a readable source label from available forward origin metadata.
        if hasattr(origin, "sender_user") and origin.sender_user:
            src = origin.sender_user.first_name or "user"
            origin_label = f"Forwarded from {src}"
        elif hasattr(origin, "sender_user_name") and origin.sender_user_name:
            origin_label = f"Forwarded from {origin.sender_user_name}"
        elif hasattr(origin, "chat") and origin.chat:
            src = origin.chat.title or origin.chat.username or "chat"
            origin_label = f"Forwarded from {src}"
        elif hasattr(origin, "author_signature") and origin.author_signature:
            origin_label = f"Forwarded from {origin.author_signature}"

        return f"[{origin_label}] {base_text}"

    return base_text


def extract_reply_context(message: Message) -> str:
    """Extract text from replied message so follow-up prompts can reference it."""
    if not message.reply_to_message:
        return ""

    replied_text = extract_message_text(message.reply_to_message)
    if not replied_text:
        return ""

    return f"[User replied to message: '{replied_text[:500]}']"


def is_name_only_ping(message_text: str) -> bool:
    lower = " ".join((message_text or "").lower().strip().split())
    return lower in NAME_ONLY_PATTERNS


def should_send_anime_image(message_text: str, anime_context: str | None) -> bool:
    """Send poster only for anime-related requests to avoid false matches like Юко -> Yuki."""
    lower = " ".join((message_text or "").lower().strip().split())

    if lower in NAME_ONLY_PATTERNS:
        return False

    if any(kw in lower for kw in ANIME_IMAGE_KEYWORDS):
        return True

    if anime_context and (
        "[Live anime data from Jikan API" in anime_context
        or "[Live currently-airing anime from Jikan API" in anime_context
    ):
        return True

    return False


def is_image_document(message: Message) -> bool:
    return bool(
        message.document
        and message.document.mime_type
        and message.document.mime_type.startswith("image/")
    )


def has_visual_media(message: Message | None) -> bool:
    if not message:
        return False
    return bool(
        message.photo
        or is_image_document(message)
        or message.video
        or message.animation
    )


def wants_media_analysis(message_text: str, message: Message) -> bool:
    """True when the user explicitly asks Yuko to look at an image/video."""
    lower = " ".join((message_text or "").lower().strip().split())
    if any(keyword in lower for keyword in VISION_INTENT_KEYWORDS):
        return True

    # Question-style wording applies whether the media is on this message
    # itself (e.g. a photo captioned "what is on photo") or on a replied-to
    # message (e.g. replying "what is this" to an earlier photo).
    target = message if has_visual_media(message) else message.reply_to_message
    if target and has_visual_media(target):
        if any(keyword in lower for keyword in VISION_REPLY_FOLLOWUPS):
            return True
        return any(marker in lower for marker in _QUESTION_MARKERS)

    return False
