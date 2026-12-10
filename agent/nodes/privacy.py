from agent.state import AgentState
from services.memory import append_chat_log
from services.users import is_opted_out


async def check_privacy(state: AgentState) -> AgentState:
    opted_out = await is_opted_out(state["user_id"])
    return {**state, "opted_out": opted_out}


def route_after_privacy(state: AgentState) -> str:
    return "end" if state.get("opted_out") else "continue"


async def log_chat(state: AgentState) -> AgentState:
    """Log every non-opted-out message to the group's short-term chat log,
    regardless of whether Yuko ends up replying."""
    await append_chat_log(
        state["chat_id"], state["user_id"], state["username"], state["text"]
    )
    return state
