from enum import StrEnum

from pydantic import BaseModel, Field


class ClauseType(StrEnum):
    TERMINATION = "termination"
    LIABILITY = "liability"
    INDEMNIFICATION = "indemnification"
    PAYMENT = "payment"
    CONFIDENTIALITY = "confidentiality"
    IP_OWNERSHIP = "ip_ownership"
    GOVERNING_LAW = "governing_law"
    AUTO_RENEWAL = "auto_renewal"
    NON_COMPETE = "non_compete"
    OTHER = "other"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Verdict(StrEnum):
    APPROVED = "approved"
    REVISE = "revise"

class SectionLabel(BaseModel):
    section: int = Field(ge=1, description="Section number shown in square brackets")
    clause_type: ClauseType


class ClauseLabels(BaseModel):
    labels: list[SectionLabel]
    
# ---- Clause extraction -------------------------------------------------

class ClauseDraft(BaseModel):
    """What the LLM returns. No ID: code assigns it."""

    heading: str | None = Field(default=None, description="Clause title if present")
    text: str = Field(min_length=1, description="Exact clause text from the contract")
    clause_type: ClauseType


class ClauseExtraction(BaseModel):
    clauses: list[ClauseDraft]


class Clause(ClauseDraft):
    id: str  # e.g. "c1", assigned by code


# ---- Playbook ----------------------------------------------------------

class PlaybookRule(BaseModel):
    id: str
    clause_type: ClauseType
    title: str
    preferred_position: str
    red_flags: list[str]


# ---- Risk assessment ---------------------------------------------------
class FindingDraft(BaseModel):
    """What the LLM returns: evidence only. Risk is computed in code."""

    matched_flag_numbers: list[int] = Field(
        default_factory=list,
        description="Numbers of the red flags this clause clearly triggers. Empty if none.",
    )
    meets_preferred_position: bool = Field(
        description="True only if the clause satisfies the playbook's preferred position"
    )
    issue: str = Field(description="One-line summary, or 'No issue found'")
    explanation: str = Field(description="Cite the exact clause words")
    suggested_revision: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)


class Finding(FindingDraft):
    clause_id: str
    rule_id: str | None = None
    risk: RiskLevel
    matched_red_flags: list[str] = Field(default_factory=list)

    
# ---- Critic ------------------------------------------------------------

class Critique(BaseModel):
    verdict: Verdict
    is_grounded: bool = Field(
        description="True only if the finding is supported by the clause text and the rule"
    )
    feedback: str

class CriticDraft(BaseModel):
    """Independent second opinion from the LLM. The verdict is derived in code."""

    matched_flag_numbers: list[int] = Field(
        default_factory=list,
        description="Numbers of the red flags this clause clearly triggers. Empty if none.",
    )
    meets_preferred_position: bool
    note: str = Field(description="One short sentence about the clause")

# ---- Human approval ----------------------------------------------------

class HumanDecision(BaseModel):
    approved: bool
    comment: str | None = None