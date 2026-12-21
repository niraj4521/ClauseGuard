from app.schemas import (
    Critique, CriticDraft, Finding, FindingDraft, PlaybookRule, RiskLevel, Verdict,
)


def _valid(nums: list[int], rule: PlaybookRule | None) -> set[int]:
    n = len(rule.red_flags) if rule else 0
    return {x for x in nums if 1 <= x <= n}


def resolve_flags(draft: FindingDraft, rule: PlaybookRule | None) -> list[str]:
    """Map flag numbers to rule text; ignore numbers the LLM invented."""
    if rule is None:
        return []
    return [rule.red_flags[n - 1] for n in sorted(_valid(draft.matched_flag_numbers, rule))]


def derive_risk(matched: list[str], meets_preferred: bool, has_rule: bool = True) -> RiskLevel:
    if not has_rule:
        return RiskLevel.MEDIUM  # no playbook basis: never declare safe, route to a human
    if matched:
        return RiskLevel.HIGH
    if meets_preferred:
        return RiskLevel.LOW
    return RiskLevel.MEDIUM

def reconcile(
    finding: Finding, draft: CriticDraft, rule: PlaybookRule | None
) -> tuple[Critique, list[int]]:
    """Compare the assessor and the independent reviewer. Returns (critique, missed flags)."""
    mine = _valid(finding.matched_flag_numbers, rule)
    theirs = _valid(draft.matched_flag_numbers, rule)
    missed, unsupported = sorted(theirs - mine), sorted(mine - theirs)

    problems: list[str] = []
    if missed:
        problems.append(
            f"A second reviewer also matched red flag(s) {missed}. Re-check them against the clause text."
        )
    if unsupported:
        problems.append(f"A second reviewer did not match red flag(s) {unsupported}. Re-check them.")
    if mine and finding.meets_preferred_position:
        problems.append("You matched red flags but also said the preferred position is met.")
    if mine and finding.issue.strip().lower().startswith("no issue"):
        problems.append("You matched red flags but wrote 'No issue found'.")
    if rule and not mine and not theirs and (
        finding.meets_preferred_position != draft.meets_preferred_position
    ):
        problems.append(
            f"A second reviewer set meets_preferred_position={draft.meets_preferred_position}. Re-check."
        )

    note = draft.note.strip().splitlines()[0][:200] if draft.note.strip() else ""
    critique = Critique(
        verdict=Verdict.REVISE if problems else Verdict.APPROVED,
        is_grounded=not unsupported,
        feedback=" ".join(problems + ([note] if note else [])),
    )
    return critique, missed


def escalate(finding: Finding, missed: list[int], rule: PlaybookRule) -> Finding:
    """Final attempt, still disagreeing: take the union of flags (fail toward caution)."""
    flags = sorted(_valid(finding.matched_flag_numbers, rule) | set(missed))
    names = [rule.red_flags[n - 1] for n in flags]
    return finding.model_copy(
        update={
            "matched_flag_numbers": flags,
            "matched_red_flags": names,
            "risk": derive_risk(names, finding.meets_preferred_position),
        }
    )