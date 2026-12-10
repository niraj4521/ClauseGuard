from app.graph.state import ReviewState
from app.schemas import RiskLevel, Verdict

RISK_ORDER = {RiskLevel.HIGH: 0, RiskLevel.MEDIUM: 1, RiskLevel.LOW: 2}


def build_report(state: ReviewState) -> str:
    clauses = {c.id: c for c in state.get("clauses", [])}
    findings = state.get("findings", {})
    critiques = state.get("critiques", {})

    ordered = sorted(findings.values(), key=lambda f: (RISK_ORDER[f.risk], f.clause_id))
    counts = {lvl: sum(f.risk == lvl for f in ordered) for lvl in RiskLevel}

    lines = [
        "# Contract Risk Report",
        f"High: {counts[RiskLevel.HIGH]} | Medium: {counts[RiskLevel.MEDIUM]} | Low: {counts[RiskLevel.LOW]}",
        "",
    ]
    for f in ordered:
        clause = clauses[f.clause_id]
        crit = critiques.get(f.clause_id)
        verified = bool(crit and crit.verdict == Verdict.APPROVED and crit.is_grounded)
        tag = "" if verified else " [UNVERIFIED]"
        lines += [
            f"## [{f.risk.value.upper()}] {clause.clause_type.value}{tag}",
            f"**Clause:** {clause.text}",
            f"**Issue:** {f.issue}",
            f"**Why:** {f.explanation}",
        ]
        if f.suggested_revision:
            lines.append(f"**Suggested revision:** {f.suggested_revision}")
        lines += [f"**Confidence:** {f.confidence:.2f}", ""]
    return "\n".join(lines)