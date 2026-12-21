from app.graph.nodes import make_extract_clauses
from app.playbook.store import get_rule, load_rules

from app.clauses import split_numbered, type_from_heading
from app.schemas import (
    ClauseDraft, ClauseExtraction, ClauseLabels, ClauseType, SectionLabel,
)

class FakeStructured:
    def __init__(self, result):
        self.result = result

    def invoke(self, _messages):
        return self.result


class FakeLLM:
    def __init__(self, result):
        self.result = result

    def with_structured_output(self, _schema):
        return FakeStructured(self.result)


DOC = "AGREEMENT\n\n1. Payment. Pay in 90 days.\n\n2. Termination. Terminate anytime.\n"


def test_split_numbered_finds_sections():
    assert split_numbered(DOC) == ["Payment. Pay in 90 days.", "Termination. Terminate anytime."]


def test_fallback_drops_clauses_not_in_document():
    fake = FakeLLM(ClauseExtraction(clauses=[
        ClauseDraft(text="Pay in 90 days.", clause_type=ClauseType.PAYMENT),
        ClauseDraft(text="Invented clause.", clause_type=ClauseType.OTHER),
    ]))
    out = make_extract_clauses(fake)({"document_text": "Pay in 90 days. Unnumbered text."})
    assert [c.text for c in out["clauses"]] == ["Pay in 90 days."]


def test_extract_sets_error_when_no_clauses():
    out = make_extract_clauses(FakeLLM(ClauseExtraction(clauses=[])))({"document_text": "gibberish"})
    assert "error" in out and "clauses" not in out


def test_every_rule_has_unique_id():
    rules = load_rules()
    assert len({r.id for r in rules}) == len(rules)


def test_get_rule_returns_none_for_other():
    assert get_rule(ClauseType.OTHER) is None
    assert get_rule(ClauseType.LIABILITY).id == "R-LIAB"

NO_HINT_DOC = "AGREEMENT\n\n1. Alpha. Foo.\n\n2. Beta. Bar.\n"


def test_numbered_path_keeps_exact_text_and_heading_hints():
    out = make_extract_clauses(FakeLLM(ClauseLabels(labels=[])))({"document_text": DOC})
    assert [c.id for c in out["clauses"]] == ["c1", "c2"]
    assert out["clauses"][0].text == "Payment. Pay in 90 days."
    assert out["clauses"][0].heading == "Payment"
    assert [c.clause_type for c in out["clauses"]] == [ClauseType.PAYMENT, ClauseType.TERMINATION]


def test_llm_labels_align_by_section_number():
    fake = FakeLLM(ClauseLabels(labels=[SectionLabel(section=2, clause_type=ClauseType.LIABILITY)]))
    out = make_extract_clauses(fake)({"document_text": NO_HINT_DOC})
    assert [c.clause_type for c in out["clauses"]] == [ClauseType.OTHER, ClauseType.LIABILITY]


def test_heading_hints():
    assert type_from_heading("Term Extension") == ClauseType.AUTO_RENEWAL
    assert type_from_heading("Payment and Termination") is None   # matches two types: defer to LLM
    assert type_from_heading("Miscellaneous") is None
    assert type_from_heading(None) is None