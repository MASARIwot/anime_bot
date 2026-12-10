import json
import logging
from datetime import datetime, timedelta

from openai import AsyncOpenAI

from config import OPENAI_API_KEY
from services import db
from services.moderation_data import is_toxic as _is_toxic

logger = logging.getLogger(__name__)

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)


# ── Blocklist ────────────────────────────────────────────────────────────────


async def load_blocklist() -> list[str]:
    async with db.get_db() as conn:
        async with conn.execute("SELECT keyword FROM blocklist_keywords") as cur:
            rows = await cur.fetchall()
    return [row[0] for row in rows]


async def add_to_blocklist(keyword: str) -> bool:
    """Add keyword to blocklist. Returns False if already present."""
    async with db.get_db() as conn:
        cur = await conn.execute(
            "INSERT OR IGNORE INTO blocklist_keywords (keyword) VALUES (?)", (keyword,)
        )
        await conn.commit()
        return cur.rowcount > 0


async def remove_from_blocklist(keyword: str) -> bool:
    """Remove keyword from blocklist. Returns False if not found."""
    async with db.get_db() as conn:
        cur = await conn.execute(
            "DELETE FROM blocklist_keywords WHERE keyword = ?", (keyword,)
        )
        await conn.commit()
        return cur.rowcount > 0


# ── Warns ────────────────────────────────────────────────────────────────────


async def add_warn(user_id: int, username: str, reason: str) -> int:
    """Add a warn entry. Returns total warn count for this user."""
    async with db.get_db() as conn:
        await conn.execute(
            "INSERT INTO warns (user_id, username, reason) VALUES (?, ?, ?)",
            (user_id, username, reason),
        )
        await conn.commit()
        async with conn.execute(
            "SELECT COUNT(*) FROM warns WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
            return row[0] if row else 0


async def get_warns(user_id: int) -> list[dict]:
    async with db.get_db() as conn:
        async with conn.execute(
            "SELECT reason, created_at FROM warns WHERE user_id = ? ORDER BY id",
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
    return [{"reason": r[0], "at": r[1]} for r in rows]


# ── Nudge / toxic check ──────────────────────────────────────────────────────

# {user_id: last_nudge_time}
_last_nudge: dict[int, datetime] = {}
NUDGE_COOLDOWN_MINUTES = 30


async def is_toxic(text: str) -> bool:
    keywords = await load_blocklist()
    return _is_toxic(text, keywords)


def can_nudge(user_id: int) -> bool:
    last = _last_nudge.get(user_id)
    if not last or datetime.now() - last > timedelta(minutes=NUDGE_COOLDOWN_MINUTES):
        _last_nudge[user_id] = datetime.now()
        return True
    return False


async def get_moderation_nudge(text: str, username: str) -> str | None:
    """Returns a soft public nudge string or None."""
    if await is_toxic(text):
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
        logger.warning("Report analysis error: %s", e)
        return {
            "verdict": "unknown",
            "severity": "low",
            "summary": "Не вдалося проаналізувати повідомлення.",
            "suggested_action": "dismiss",
            "blocklist_keyword": None,
        }
