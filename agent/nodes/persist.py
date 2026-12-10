from agent.state import AgentState
from services.memory import append_history, update_facts
from services.vector_memory import embed


async def persist(state: AgentState) -> AgentState:
    """Store this exchange (with embeddings for semantic recall) and any new facts."""
    response = state.get("response") or {}
    user_id = state["user_id"]
    chat_id = state["chat_id"]
    text = state["text"]

    user_embedding = await embed(text)
    await append_history(user_id, chat_id, "user", text, embedding=user_embedding)

    reply_text = response.get("text")
    if reply_text:
        assistant_embedding = await embed(reply_text)
        await append_history(
            user_id, chat_id, "assistant", reply_text, embedding=assistant_embedding
        )

    remember = response.get("remember")
    if remember:
        await update_facts(user_id, remember)

    return state
