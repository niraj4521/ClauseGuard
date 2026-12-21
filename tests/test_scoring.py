from app.graph.scoring import derive_risk, escalate, reconcile, resolve_flags
from app.playbook.store import get_rule
from app.schemas import ClauseType, CriticDraft, Finding, FindingDraft, RiskLevel, Verdict

RULE = get_rule(ClauseType.LIABILITY)


def draft(flags, meets=False):
    return FindingDraft(
        matched_flag_numbers=flags, meets_preferred_position=meets,
        issue="problem", explanation="e", confidence=0.9,
    )


def make_finding(flags, meets=False, issue="problem"):
    d = draft(flags, meets)
    d.issue = issue
    matched = resolve_flags(d, RULE)
    return Finding(
        **d.model_dump(), clause_id="c1", rule_id=RULE.id,
        matched_red_flags=matched, risk=derive_risk(matched, meets),
    )


def critic(flags, meets=False):
    return CriticDraft(matched_flag_numbers=flags, meets_preferred_position=meets, note="n")


def test_invented_flag_numbers_are_ignored():
    assert resolve_flags(draft([99, 0, -1]), RULE) == []


def test_valid_flags_resolve_to_rule_text():
    assert resolve_flags(draft([1]), RULE) == [RULE.red_flags[0]]


def test_risk_policy():
    assert derive_risk(["x"], False) == RiskLevel.HIGH
    assert derive_risk([], True) == RiskLevel.LOW
    assert derive_risk([], False) == RiskLevel.MEDIUM


def test_reconcile_agreement_approves():
    c, missed = reconcile(make_finding([1]), critic([1]), RULE)
    assert c.verdict == Verdict.APPROVED and missed == []


def test_reconcile_missed_flag_requests_revision():
    c, missed = reconcile(make_finding([]), critic([1, 2]), RULE)
    assert c.verdict == Verdict.REVISE and missed == [1, 2]


def test_reconcile_ignores_invented_reviewer_numbers():
    c, _ = reconcile(make_finding([]), critic([99]), RULE)
    assert c.verdict == Verdict.APPROVED


def test_reconcile_flags_contradiction():
    c, _ = reconcile(make_finding([1], meets=True), critic([1]), RULE)
    assert c.verdict == Verdict.REVISE


def test_reconcile_flags_no_issue_text_with_matched_flags():
    c, _ = reconcile(make_finding([1], issue="No issue found"), critic([1]), RULE)
    assert c.verdict == Verdict.REVISE


def test_escalate_adds_missed_flags_and_raises_risk():
    f = escalate(make_finding([]), [1], RULE)
    assert f.risk == RiskLevel.HIGH
    assert f.matched_red_flags == [RULE.red_flags[0]]


def test_reconcile_truncates_rambling_note():
    long = CriticDraft(matched_flag_numbers=[1], meets_preferred_position=False, note="word " * 500)
    c, _ = reconcile(make_finding([1]), long, RULE)
    assert len(c.feedback) <= 400

def test_no_rule_is_never_low_or_high():
    assert derive_risk([], True, has_rule=False) == RiskLevel.MEDIUM