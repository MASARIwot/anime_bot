from agent.state import AgentState
from services.moderation import can_nudge, get_moderation_nudge


async def moderate(state: AgentState) -> AgentState:
    """Flag toxic messages with a soft public nudge (rate-limited per user)."""
    nudge = await get_moderation_nudge(state["text"], state["username"])
    if nudge and can_nudge(state["user_id"]):
        return {**state, "nudge": nudge}
    return state


def route_after_moderate(state: AgentState) -> str:
    return "end" if state.get("nudge") else "continue"
