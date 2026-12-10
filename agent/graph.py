from langgraph.graph import END, START, StateGraph

from agent.nodes.gate import gate, route_after_gate
from agent.nodes.ingest import ingest
from agent.nodes.moderate import moderate, route_after_moderate
from agent.nodes.persist import persist
from agent.nodes.privacy import check_privacy, log_chat, route_after_privacy
from agent.nodes.recall import recall
from agent.nodes.respond import respond
from agent.nodes.route_intent import route_intent
from agent.nodes.tools import run_tools
from agent.nodes.vibe import classify_vibe
from agent.state import AgentState


def build_graph():
    graph = StateGraph(AgentState)

    graph.add_node("ingest", ingest)
    graph.add_node("moderate", moderate)
    graph.add_node("check_privacy", check_privacy)
    graph.add_node("log_chat", log_chat)
    graph.add_node("gate", gate)
    graph.add_node("recall", recall)
    graph.add_node("classify_vibe", classify_vibe)
    graph.add_node("route_intent", route_intent)
    graph.add_node("run_tools", run_tools)
    graph.add_node("respond", respond)
    graph.add_node("persist", persist)

    graph.add_edge(START, "ingest")
    graph.add_edge("ingest", "moderate")
    graph.add_conditional_edges(
        "moderate", route_after_moderate, {"end": END, "continue": "check_privacy"}
    )
    graph.add_conditional_edges(
        "check_privacy", route_after_privacy, {"end": END, "continue": "log_chat"}
    )
    graph.add_edge("log_chat", "gate")
    graph.add_conditional_edges(
        "gate", route_after_gate, {"end": END, "continue": "recall"}
    )
    graph.add_edge("recall", "classify_vibe")
    graph.add_edge("classify_vibe", "route_intent")
    graph.add_edge("route_intent", "run_tools")
    graph.add_edge("run_tools", "respond")
    graph.add_edge("respond", "persist")
    graph.add_edge("persist", END)

    return graph.compile()


graph = build_graph()
