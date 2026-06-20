import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pymorphy3
from openai import AsyncOpenAI

from config import OPENAI_API_KEY

morph = pymorphy3.MorphAnalyzer(lang="uk")

_client = AsyncOpenAI(api_key=OPENAI_API_KEY)

DATA_DIR = Path("data")
_BLOCKLIST_FILE = DATA_DIR / "blocklist.json"
_WARNS_FILE = DATA_DIR / "warns.json"

# ── Blocklist ────────────────────────────────────────────────────────────────
#
# Two kinds of entries are kept separate on purpose:
#
#   _DEFAULT_LEMMAS  – single words. Matched after lemmatizing the message,
#                       so "тупа", "тупого", "тупіший" all match "тупий"
#                       without listing every inflected form by hand.
#   _DEFAULT_PHRASES – multi-word strings. Lemmatizing word-by-word loses
#                       word order/adjacency, so phrases are matched as
#                       normalized substrings instead.
#
# The on-disk blocklist.json stays a flat list of strings for backwards
# compatibility / easy editing via add_to_blocklist. At load time we split
# it into lemmas vs phrases based on whether it contains whitespace.

_DEFAULT_LEMMAS = [
    # English
    "idiot",
    "stupid",
    "hate",
    "kill",
    "trash",
    "moron",
    "dumbass",
    "loser",
    "retard",
    "freak",
    "pathetic",
    "worthless",
    "garbage",
    "scum",
    "clown",
    "imbecile",
    "asshole",
    "bitch",
    "bastard",
    "ugly",
    "disgusting",
    # Ukrainian — mild insults / dismissive
    "Блять",
    "тупий",
    "дурень",
    "дура",
    "дурепа",
    "дурило",
    "дурник",
    "ідіот",
    "ідіотка",
    "ідіотський",
    "кретин",
    "кретинка",
    "придурок",
    "придурка",
    "придуркуватий",
    "телепень",
    "бовдур",
    "осел",
    "ослиця",
    "лошара",
    "лох",
    "лохиня",
    "невдаха",
    "лузер",
    "нікчема",
    "нікчемний",
    # Ukrainian — strong insults / profanity
    "мудак",
    "мудачка",
    "мудило",
    "довбойоб",
    "довбень",
    "дебіл",
    "дебілка",
    "дебільний",
    "виродок",
    "виродка",
    "гнида",
    "падло",
    "сволота",
    "паскуда",
    "погань",
    "чмо",
    "опущений",
    "свиня",
    "тварюка",
    "тварина",
    "скотина",
    "скот",
    "гімно",
    "гомно",
    "лайно",
    "мотлох",
    "сміття",
    "сука",
    "сучка",
    "сучий",
    "хуйло",
    "хуйня",
    "пизда",
    "піздюк",
    "йобаний",
    "довбаний",
    # Ukrainian — ableist slurs
    "даун",
    "відсталий",
    "ущербний",
    # Ukrainian — threats (highest severity; consider routing separately)
    "здохнути",
]

_DEFAULT_PHRASES = [
    "shut up",
    "hate you",
    "screw you",
    "go to hell",
    "заткни пащу",
    "стули пельку",
    "закрий рота",
    "заткнись",
    "заткнися",
    "відвали",
    "ненавиджу тебе",
    "іди нахуй",
    "пішов нахуй",
    "пішла нахуй",
    "іди в сраку",
    "пішов в сраку",
    "в пизду",
    "іди до біса",
    "іди на хрін",
    "вб'ю тебе",
    "вбий себе",
    "іди здохни",
    "я тебе знайду",
    "ти труп",
]

_DEFAULT_KEYWORDS = _DEFAULT_LEMMAS + _DEFAULT_PHRASES


def _load_blocklist() -> list[str]:
    if _BLOCKLIST_FILE.exists():
        return json.loads(_BLOCKLIST_FILE.read_text(encoding="utf-8"))
    _save_blocklist(_DEFAULT_KEYWORDS)
    return list(_DEFAULT_KEYWORDS)


def _save_blocklist(keywords: list[str]):
    DATA_DIR.mkdir(exist_ok=True)
    _BLOCKLIST_FILE.write_text(
        json.dumps(keywords, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# Mutable list — loaded from disk on startup, mutations persist immediately.
# Kept as a flat list (same shape as before) so existing callers/imports of
# TOXIC_KEYWORDS, add_to_blocklist, remove_from_blocklist don't break.
TOXIC_KEYWORDS: list[str] = _load_blocklist()


def _split_keywords(keywords: list[str]) -> tuple[set[str], list[str]]:
    """Split flat keyword list into {lemmas} and [phrases] for matching."""
    lemmas = set()
    phrases = []
    for kw in keywords:
        kw = kw.strip().lower()
        if not kw:
            continue
        if " " in kw:
            phrases.append(kw)
        else:
            # Normalize stored keyword to its own lemma too, so manually
            # added inflected forms (e.g. someone adds "тупого") still work.
            lemmas.add(_lemma(kw))
    return lemmas, phrases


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
    _WARNS_FILE.write_text(
        json.dumps(warns, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def add_warn(user_id: int, username: str, reason: str) -> int:
    """Add a warn entry. Returns total warn count for this user."""
    warns = _load_warns()
    key = str(user_id)
    if key not in warns:
        warns[key] = {"username": username, "entries": []}
    warns[key]["entries"].append(
        {
            "reason": reason,
            "at": datetime.now().isoformat(timespec="seconds"),
        }
    )
    _save_warns(warns)
    return len(warns[key]["entries"])


def get_warns(user_id: int) -> list[dict]:
    warns = _load_warns()
    return warns.get(str(user_id), {}).get("entries", [])


# ── Nudge / toxic check ──────────────────────────────────────────────────────

# {user_id: last_nudge_time}
_last_nudge: dict[int, datetime] = {}
NUDGE_COOLDOWN_MINUTES = 30

_WORD_RE = re.compile(r"\b[а-яіїєґa-z]+\b", re.UNICODE)


def _lemma(word: str) -> str:
    """Lemmatize a single word. Ukrainian via pymorphy3; ASCII words pass
    through unchanged (pymorphy3's uk dict doesn't cover English)."""
    if re.fullmatch(r"[a-z]+", word):
        return word
    return morph.parse(word)[0].normal_form


def _collapse_letter_spacing(text: str) -> str:
    """Collapse spaced-out single-letter evasion, e.g. 'т у п и й' -> 'тупий',
    without merging genuinely separate words like 'ти тупий'.

    Works by finding runs of 3+ single letters each separated by exactly
    one space/dot/dash/underscore and squashing each run.
    """
    pattern = re.compile(r"\b(?:\w[.\*\-_]?\s){2,}\w\b", re.UNICODE)

    def squash(match: re.Match) -> str:
        return re.sub(r"[\s.\*\-_]+", "", match.group(0))

    return pattern.sub(squash, text)


def _normalize(text: str) -> str:
    """Lowercase, collapse letter-spacing evasion, strip punctuation."""
    text = text.lower()
    text = _collapse_letter_spacing(text)
    text = re.sub(r"[^\w\sіїєґ]", " ", text, flags=re.UNICODE)
    return text


def _get_lemmas(text: str) -> set[str]:
    words = _WORD_RE.findall(text)
    return {_lemma(w) for w in words}


def is_toxic(text: str) -> bool:
    norm = _normalize(text)
    lemma_set, phrase_list = _split_keywords(TOXIC_KEYWORDS)

    if any(phrase in norm for phrase in phrase_list):
        return True

    if _get_lemmas(norm) & lemma_set:
        return True

    return False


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
