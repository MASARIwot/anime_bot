from agent import runtime_state
from agent.state import AgentState
from agent.text_utils import NAME_TRIGGER_KEYWORDS, TRIGGER_KEYWORDS
from config import current_config


def _should_reply(state: AgentState) -> tuple[bool, str]:
    """Returns (should_reply, reply_trigger_context)."""
    message = state["message"]
    bot_id = state["bot_id"]
    lower = state["text"].lower()

    # always reply if directly replied to bot's message
    if message.reply_to_message and message.reply_to_message.from_user.id == bot_id:
        ctx = runtime_state.get_bot_message_context(message.reply_to_message.message_id)
        return True, f"[User replied to your message: '{ctx}']"

    # always reply if @mentioned
    entities = list(message.entities or []) + list(message.caption_entities or [])
    for entity in entities:
        if entity.type == "mention":
            return True, ""

    # always reply if addressed by name directly (no cooldown), tolerant of
    # common misspellings (e.g. "youko")
    if any(name in lower for name in NAME_TRIGGER_KEYWORDS):
        return True, "direct"

    # random chime-in on other trigger keywords, with cooldown
    has_trigger = any(kw in lower for kw in TRIGGER_KEYWORDS)
    config = state.get("app_config") or current_config()
    if has_trigger and not runtime_state.last_reply_within(
        message.chat.id, config.bot_reply_cooldown_seconds
    ):
        return True, ""

    return False, ""


async def gate(state: AgentState) -> AgentState:
    should_reply, reply_trigger = _should_reply(state)
    return {**state, "should_reply": should_reply, "reply_trigger": reply_trigger}


def route_after_gate(state: AgentState) -> str:
    return "continue" if state.get("should_reply") else "end"
