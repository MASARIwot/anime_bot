import json
from pathlib import Path

DATA_DIR = Path("data")
HISTORY_MAX = 20  # messages (10 exchanges)
CHAT_LOG_MAX = 30  # recent group messages fed as context


def _history_path(user_id: int) -> Path:
    return DATA_DIR / f"history_{user_id}.json"


def _facts_path(user_id: int) -> Path:
    return DATA_DIR / f"facts_{user_id}.json"


def load_history(user_id: int) -> list[dict]:
    path = _history_path(user_id)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return []


def save_history(user_id: int, history: list[dict]):
    DATA_DIR.mkdir(exist_ok=True)
    # keep only the last HISTORY_MAX messages
    trimmed = history[-HISTORY_MAX:]
    _history_path(user_id).write_text(
        json.dumps(trimmed, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def append_history(user_id: int, role: str, content: str):
    history = load_history(user_id)
    history.append({"role": role, "content": content})
    save_history(user_id, history)


def load_facts(user_id: int) -> dict:
    path = _facts_path(user_id)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_facts(user_id: int, facts: dict):
    DATA_DIR.mkdir(exist_ok=True)
    _facts_path(user_id).write_text(
        json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def update_facts(user_id: int, new_facts: dict):
    """Merge new facts into existing ones."""
    facts = load_facts(user_id)
    facts.update(new_facts)
    save_facts(user_id, facts)


# --- Group chat log (all messages, regardless of whether Yuko replied) ---


def _chat_log_path(chat_id: int) -> Path:
    return DATA_DIR / f"chatlog_{chat_id}.json"


def load_chat_log(chat_id: int) -> list[dict]:
    path = _chat_log_path(chat_id)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return []


def append_chat_log(chat_id: int, username: str, text: str):
    DATA_DIR.mkdir(exist_ok=True)
    log = load_chat_log(chat_id)
    log.append({"username": username, "text": text})
    log = log[-CHAT_LOG_MAX:]
    _chat_log_path(chat_id).write_text(
        json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def format_chat_log(chat_id: int) -> str:
    log = load_chat_log(chat_id)
    if not log:
        return ""
    lines = [f"{e['username']}: {e['text']}" for e in log]
    return "[Recent group conversation:]\n" + "\n".join(lines)
