from agent.state import AgentState
from agent.text_utils import extract_message_text


async def ingest(state: AgentState) -> AgentState:
    """Extract the best-effort text (with media/forward markers) from the message."""
    text = extract_message_text(state["message"])
    return {**state, "text": text}
