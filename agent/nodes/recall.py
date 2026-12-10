from agent.state import AgentState
from agent.text_utils import extract_reply_context
from services.memory import format_chat_log, load_facts
from services.vector_memory import search as semantic_search


async def recall(state: AgentState) -> AgentState:
    """Load short-term group context, known facts, and semantically relevant
    long-term memories for this user."""
    chat_context = await format_chat_log(state["chat_id"])
    facts = await load_facts(state["user_id"])
    memories = await semantic_search(state["user_id"], state["text"], k=5)
    reply_context = extract_reply_context(state["message"])

    return {
        **state,
        "chat_context": chat_context,
        "facts": facts,
        "memories": memories,
        "reply_context": reply_context,
    }
