import os

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
HEALTHCHECK_HOST = os.getenv("HEALTHCHECK_HOST", "0.0.0.0")
HEALTHCHECK_PORT = int(os.getenv("PORT", "8080"))


def _parse_ids(env_value: str | None, default: list[int]) -> list[int]:
    if not env_value:
        return default
    return [int(part) for part in env_value.split(",") if part.strip()]


# Telegram user IDs allowed to use admin commands (comma-separated in ADMIN_IDS env var)
# Get yours by forwarding a message to @userinfobot
ADMIN_IDS = _parse_ids(os.getenv("ADMIN_IDS"), [277742269])

# Chat ID where /idea feedback gets forwarded (group or private chat)
# Get it by adding @userinfobot to the group, or forwarding a message from it
FEEDBACK_CHAT_ID = int(os.getenv("FEEDBACK_CHAT_ID", "-160257393"))

# Chat ID where moderation reports are sent (can be same as FEEDBACK_CHAT_ID or a separate group)
MODERATION_CHAT_ID = int(os.getenv("MODERATION_CHAT_ID", "-5413452603"))

# Sticker file IDs
STICKERS = {
    "greeting": "BQADAgADjAgAAgP7RwJ0HApK033ZMQI",
    "sad": "BQADAgADiggAAgP7RwISczJpa9hUMAI",
    "shy": "BQADAgADjggAAgP7RwL4PBpeqRsWGwI",
    "scared": "BQADAgADjQcAAgP7RwJ1CBW45lNNHAI",
    "kso": "BQADAgADkAgAAgP7RwJM4vHYO_YI4QI",
}

# Rate limiting
STICKER_COOLDOWN_SECONDS = 120  # max 1 sticker per 2 min per chat
BOT_REPLY_COOLDOWN_SECONDS = 30  # min gap between unprompted replies
RANDOM_REPLY_CHANCE = 0.07  # 7% chance to chime in on trigger keywords

