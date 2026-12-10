from app.graph.builder import build_graph
from app.graph.clause_graph import MAX_ATTEMPTS, make_clause_graph
from app.schemas import (
    Clause, ClauseDraft, ClauseExtraction, ClauseType, CriticDraft,
    FindingDraft, RiskLevel, Verdict,
)


class ScriptedLLM:
    """Returns scripted outputs per schema; the last item repeats forever."""

    def __init__(self, script):
        self.script = {k: list(v) for k, v in script.items()}
        self.calls = []

    def with_structured_output(self, schema):
        outer = self

        class _Structured:
            def invoke(self, messages):
                outer.calls.append((schema, messages))
                queue = outer.script[schema]
                return queue.pop(0) if len(queue) > 1 else queue[0]

        return _Structured()


def finding(risk=RiskLevel.HIGH):
    flags = [1] if risk == RiskLevel.HIGH else []
    return FindingDraft(
        matched_flag_numbers=flags,
        meets_preferred_position=(risk == RiskLevel.LOW),
        issue="issue", explanation="why", confidence=0.9,
    )


def critique(verdict, grounded=True, feedback="ok"):
    """Scripted second reviewer. finding(HIGH) matches flag [1] on the liability rule."""
    if verdict == Verdict.REVISE:
        flags = [1, 2]       # reviewer sees more flags than the assessor
    elif not grounded:
        flags = []           # reviewer sees none of the assessor's flags
    else:
        flags = [1]          # agrees with finding(HIGH)
    return CriticDraft(matched_flag_numbers=flags, meets_preferred_position=False, note=feedback)


CLAUSE = Clause(id="c1", text="Liability is unlimited.", clause_type=ClauseType.LIABILITY)


def count(llm, schema):
    return sum(1 for s, _ in llm.calls if s is schema)


def test_approved_first_time_runs_once():
    llm = ScriptedLLM({FindingDraft: [finding()], CriticDraft: [critique(Verdict.APPROVED)]})
    out = make_clause_graph(llm).invoke({"clause": CLAUSE, "feedback": None, "attempts": 0})
    assert out["attempts"] == 1
    assert count(llm, FindingDraft) == 1


def test_revise_then_approved_retries_with_feedback():
    llm = ScriptedLLM({
        FindingDraft: [finding(RiskLevel.LOW), finding(RiskLevel.HIGH)],
        CriticDraft: [critique(Verdict.REVISE, feedback="too lenient"), critique(Verdict.APPROVED)],
    })
    out = make_clause_graph(llm).invoke({"clause": CLAUSE, "feedback": None, "attempts": 0})
    assert out["attempts"] == 2
    assert out["finding"].risk == RiskLevel.HIGH
    second_assess_prompt = [m for s, m in llm.calls if s is FindingDraft][1][1][1]
    assert "too lenient" in second_assess_prompt


def test_retry_loop_stops_at_max_attempts():
    llm = ScriptedLLM({FindingDraft: [finding(RiskLevel.LOW)], CriticDraft: [critique(Verdict.REVISE)]})
    out = make_clause_graph(llm).invoke({"clause": CLAUSE, "feedback": None, "attempts": 0})
    assert out["attempts"] == MAX_ATTEMPTS
    assert out["critique"].verdict == Verdict.REVISE


def test_unresolved_disagreement_escalates_to_high():
    llm = ScriptedLLM({FindingDraft: [finding(RiskLevel.LOW)], CriticDraft: [critique(Verdict.REVISE)]})
    out = make_clause_graph(llm).invoke({"clause": CLAUSE, "feedback": None, "attempts": 0})
    assert out["finding"].risk == RiskLevel.HIGH
    assert out["finding"].matched_red_flags


def test_unsupported_flag_triggers_retry():
    llm = ScriptedLLM({
        FindingDraft: [finding()],
        CriticDraft: [critique(Verdict.APPROVED, grounded=False), critique(Verdict.APPROVED)],
    })
    out = make_clause_graph(llm).invoke({"clause": CLAUSE, "feedback": None, "attempts": 0})
    assert out["attempts"] == 2


def test_full_graph_fans_out_and_builds_report():
    llm = ScriptedLLM({
        ClauseExtraction: [ClauseExtraction(clauses=[
            ClauseDraft(text="Unlimited liability.", clause_type=ClauseType.LIABILITY),
            ClauseDraft(text="Pay in 90 days.", clause_type=ClauseType.PAYMENT),
        ])],
        FindingDraft: [finding()],
        CriticDraft: [critique(Verdict.APPROVED)],
    })
    result = build_graph(llm).invoke({"review_id": "t1", "document_text": "Unlimited liability. Pay in 90 days."})
    assert set(result["findings"]) == {"c1", "c2"}
    assert "Contract Risk Report" in result["report"]
    assert "[UNVERIFIED]" not in result["report"]


def test_full_graph_stops_on_extraction_error():
    llm = ScriptedLLM({ClauseExtraction: [ClauseExtraction(clauses=[])]})
    result = build_graph(llm).invoke({"review_id": "t2", "document_text": "x"})
    assert result.get("error")
    assert not result.get("findings")