import json
from datetime import datetime, timedelta
from pathlib import Path
from openai import AsyncOpenAI
from config import OPENAI_API_KEY

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)

DATA_DIR = Path("data")
_BLOCKLIST_FILE = DATA_DIR / "blocklist.json"
_WARNS_FILE = DATA_DIR / "warns.json"

# ── Blocklist ────────────────────────────────────────────────────────────────

_DEFAULT_KEYWORDS = [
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


def _load_blocklist() -> list[str]:
    if _BLOCKLIST_FILE.exists():
        return json.loads(_BLOCKLIST_FILE.read_text(encoding="utf-8"))
    _save_blocklist(_DEFAULT_KEYWORDS)
    return list(_DEFAULT_KEYWORDS)


def _save_blocklist(keywords: list[str]):
    DATA_DIR.mkdir(exist_ok=True)
    _BLOCKLIST_FILE.write_text(json.dumps(keywords, ensure_ascii=False, indent=2), encoding="utf-8")


# Mutable list — loaded from disk on startup, mutations persist immediately
TOXIC_KEYWORDS: list[str] = _load_blocklist()


def add_to_blocklist(keyword: str) -> bool:
    """Add keyword to blocklist. Returns False if already present."""
    if keyword in TOXIC_KEYWORDS:
        return False
    TOXIC_KEYWORDS.append(keyword)
    _save_blocklist(TOXIC_KEYWORDS)
    return True


def remove_from_blocklist(keyword: str) -> bool:
    """Remove keyword from blocklist. Returns False if not found."""
    if keyword not in TOXIC_KEYWORDS:
        return False
    TOXIC_KEYWORDS.remove(keyword)
    _save_blocklist(TOXIC_KEYWORDS)
    return True


# ── Warns ────────────────────────────────────────────────────────────────────

def _load_warns() -> dict:
    if _WARNS_FILE.exists():
        return json.loads(_WARNS_FILE.read_text(encoding="utf-8"))
    return {}


def _save_warns(warns: dict):
    DATA_DIR.mkdir(exist_ok=True)
    _WARNS_FILE.write_text(json.dumps(warns, ensure_ascii=False, indent=2), encoding="utf-8")


def add_warn(user_id: int, username: str, reason: str) -> int:
    """Add a warn entry. Returns total warn count for this user."""
    warns = _load_warns()
    key = str(user_id)
    if key not in warns:
        warns[key] = {"username": username, "entries": []}
    warns[key]["entries"].append({
        "reason": reason,
        "at": datetime.now().isoformat(timespec="seconds"),
    })
    _save_warns(warns)
    return len(warns[key]["entries"])


def get_warns(user_id: int) -> list[dict]:
    warns = _load_warns()
    return warns.get(str(user_id), {}).get("entries", [])


# ── Nudge / toxic check ──────────────────────────────────────────────────────

# {user_id: last_nudge_time}
_last_nudge: dict[int, datetime] = {}
NUDGE_COOLDOWN_MINUTES = 30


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


async def analyze_report(reported_text: str, reason: str) -> dict:
    """
    Ask LLM to evaluate a reported message.
    Returns verdict, severity, summary, suggested_action, blocklist_keyword.
    """
    prompt = f"""You are a moderation assistant for a Ukrainian anime community Telegram group.

A user reported this message:
\"\"\"{reported_text}\"\"\"

Reason given by reporter: {reason or 'no reason provided'}

Analyze the message and respond with valid JSON only:
{{
  "verdict": "toxic" | "spam" | "offtopic" | "fine",
  "severity": "high" | "medium" | "low",
  "summary": "one sentence in Ukrainian explaining your verdict",
  "suggested_action": "warn" | "add_to_blocklist" | "dismiss",
  "blocklist_keyword": "specific word or short phrase to block if relevant, otherwise null"
}}"""
    try:
        response = await _client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
        )
        return json.loads(response.choices[0].message.content)
    except Exception as e:
        print(f"Report analysis error: {e}")
        return {
            "verdict": "unknown",
            "severity": "low",
            "summary": "Не вдалося проаналізувати повідомлення.",
            "suggested_action": "dismiss",
            "blocklist_keyword": None,
        }
