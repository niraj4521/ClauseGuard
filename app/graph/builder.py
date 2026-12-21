import logging
import time

from app.schemas import Critique, Finding, HumanDecision, RiskLevel, Verdict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from app.graph.clause_graph import make_clause_graph
from app.graph.nodes import make_extract_clauses
from app.graph.report import build_report
from app.graph.state import ReviewState
from app.schemas import HumanDecision, RiskLevel, Verdict
from app.logging_config import log_event

LOW_CONFIDENCE = 0.6


def _cid_key(cid: str) -> int:
    return int(cid[1:])


def fan_out(state: ReviewState):
    if state.get("error"):
        return END
    return [
        Send(
            "review_clause",
            {
                "clause": c,
                "feedback": None,
                "attempts": 0,
                "review_id": state.get("review_id"),
            },
        )
        for c in state["clauses"]
    ]


def needs_attention(state: ReviewState) -> list[str]:
    """Clauses a human should look at: unverified by the reviewers, or low confidence."""
    critiques = state.get("critiques", {})
    ids = []
    for cid, f in state.get("findings", {}).items():
        k = critiques.get(cid)
        verified = bool(k and k.verdict == Verdict.APPROVED and k.is_grounded)
        if not verified or f.confidence < LOW_CONFIDENCE:
            ids.append(cid)
    return sorted(ids, key=_cid_key)


def approval_payload(state: ReviewState) -> dict:
    """JSON-serializable summary shown to the human reviewer."""
    clauses = {c.id: c for c in state.get("clauses", [])}
    findings = state.get("findings", {})
    flagged = set(needs_attention(state))
    return {
        "review_id": state.get("review_id"),
        "summary": {lvl.value: sum(f.risk == lvl for f in findings.values()) for lvl in RiskLevel},
        "needs_attention": sorted(flagged, key=_cid_key),
        "findings": [
            {
                "clause_id": cid,
                "clause_type": clauses[cid].clause_type.value,
                "clause_text": clauses[cid].text,
                "risk": f.risk.value,
                "issue": f.issue,
                "matched_red_flags": f.matched_red_flags,
                "confidence": f.confidence,
                "needs_attention": cid in flagged,
            }
            for cid, f in sorted(findings.items(), key=lambda kv: _cid_key(kv[0]))
        ],
    }

log = logging.getLogger("clauseguard")
CLAUSE_RETRIES = 2  # extra tries after the first, for transient LLM/network errors


def _failed_review(clause) -> dict:
    """Placeholder when a clause cannot be reviewed. Always routed to a human."""
    finding = Finding(
        clause_id=clause.id,
        rule_id=None,
        risk=RiskLevel.MEDIUM,
        matched_red_flags=[],
        matched_flag_numbers=[],
        meets_preferred_position=False,
        issue="Automated review failed for this clause",
        explanation="The automated review could not be completed. Review this clause manually.",
        suggested_revision=None,
        confidence=0.0,
    )
    critique = Critique(
        verdict=Verdict.REVISE, is_grounded=False,
        feedback="Automated review failed; needs manual review.",
    )
    return {
        "findings": {clause.id: finding},
        "critiques": {clause.id: critique},
        "attempts": {clause.id: 0},
    }

def build_graph(llm, checkpointer=None, require_approval=True, retry_backoff_s: float = 1.0):
    clause_graph = make_clause_graph(llm)

    def review_clause(payload: dict) -> dict:
        clause = payload["clause"]
        review_id = payload.get("review_id")
        sub_input = {k: v for k, v in payload.items() if k != "review_id"}
        t0 = time.perf_counter()
        for attempt in range(CLAUSE_RETRIES + 1):
            try:
                out = clause_graph.invoke(sub_input)
                log_event(
                    log, "clause_reviewed", review_id=review_id, clause_id=clause.id,
                    clause_type=clause.clause_type.value, risk=out["finding"].risk.value,
                    attempts=out["attempts"], seconds=round(time.perf_counter() - t0, 1),
                )
                return {
                    "findings": {clause.id: out["finding"]},
                    "critiques": {clause.id: out["critique"]},
                    "attempts": {clause.id: out["attempts"]},
                }
            except Exception:
                log.exception("clause_attempt_failed", extra={"ctx": {
                    "review_id": review_id, "clause_id": clause.id,
                    "try": attempt + 1, "of": CLAUSE_RETRIES + 1}})
                if attempt < CLAUSE_RETRIES:
                    time.sleep(retry_backoff_s * (attempt + 1))
        log_event(log, "clause_failed", logging.ERROR, review_id=review_id, clause_id=clause.id)
        return _failed_review(clause)

    def human_approval(state: ReviewState) -> dict:
        # Re-runs from the top on resume: keep everything before interrupt() side-effect free.
        if not require_approval:
            return {"human_decision": HumanDecision(approved=True, comment="auto-approved")}
        answer = interrupt(approval_payload(state))
        return {"human_decision": HumanDecision.model_validate(answer)}

    def route_after_approval(state: ReviewState) -> str:
        decision = state.get("human_decision")
        return "compile_report" if decision and decision.approved else END

    def compile_report(state: ReviewState) -> dict:
        return {"report": build_report(state)}

    g = StateGraph(ReviewState)
    g.add_node("extract_clauses", make_extract_clauses(llm))
    g.add_node("review_clause", review_clause)
    g.add_node("human_approval", human_approval)
    g.add_node("compile_report", compile_report)

    g.add_edge(START, "extract_clauses")
    g.add_conditional_edges("extract_clauses", fan_out, ["review_clause", END])
    g.add_edge("review_clause", "human_approval")
    g.add_conditional_edges("human_approval", route_after_approval, ["compile_report", END])
    g.add_edge("compile_report", END)
    return g.compile(checkpointer=checkpointer)