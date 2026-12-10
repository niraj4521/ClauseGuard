from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.graph.clause_graph import make_clause_graph
from app.graph.nodes import make_extract_clauses
from app.graph.report import build_report
from app.graph.state import ReviewState


def fan_out(state: ReviewState):
    if state.get("error"):
        return END
    return [
        Send("review_clause", {"clause": c, "feedback": None, "attempts": 0})
        for c in state["clauses"]
    ]


def build_graph(llm, checkpointer=None):
    clause_graph = make_clause_graph(llm)

    def review_clause(payload: dict) -> dict:
        out = clause_graph.invoke(payload)
        cid = payload["clause"].id
        return {
            "findings": {cid: out["finding"]},
            "critiques": {cid: out["critique"]},
            "attempts": {cid: out["attempts"]},
        }

    def compile_report(state: ReviewState) -> dict:
        return {"report": build_report(state)}

    g = StateGraph(ReviewState)
    g.add_node("extract_clauses", make_extract_clauses(llm))
    g.add_node("review_clause", review_clause)
    g.add_node("compile_report", compile_report)

    g.add_edge(START, "extract_clauses")
    g.add_conditional_edges("extract_clauses", fan_out, ["review_clause", END])
    g.add_edge("review_clause", "compile_report")
    g.add_edge("compile_report", END)
    return g.compile(checkpointer=checkpointer)