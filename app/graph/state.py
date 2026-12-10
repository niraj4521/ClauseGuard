from typing import Annotated, TypedDict

from app.schemas import Clause, Critique, Finding, HumanDecision


def merge_dicts(left: dict | None, right: dict | None) -> dict:
    """Reducer: later writes for the same key replace earlier ones."""
    return {**(left or {}), **(right or {})}


class ReviewState(TypedDict, total=False):
    review_id: str
    document_text: str
    clauses: list[Clause]
    findings: Annotated[dict[str, Finding], merge_dicts]
    critiques: Annotated[dict[str, Critique], merge_dicts]
    attempts: Annotated[dict[str, int], merge_dicts]
    human_decision: HumanDecision | None
    report: str | None
    error: str | None