import re
from app.schemas import ClauseType


_SECTION = re.compile(r"(?m)^[ \t]*(\d{1,2})[.)][ \t]+")
_HEADING = re.compile(r"^([A-Z][A-Za-z\-/ ]{2,40})\.\s")

# Unambiguous stems from standard legal headings. Anything else goes to the LLM.
HEADING_HINTS: dict[ClauseType, tuple[str, ...]] = {
    ClauseType.PAYMENT: ("payment", "invoice"),
    ClauseType.TERMINATION: ("terminat",),
    ClauseType.LIABILITY: ("liabilit",),
    ClauseType.INDEMNIFICATION: ("indemn",),
    ClauseType.CONFIDENTIALITY: ("confidential", "non-disclosure", "nondisclosure", "secrecy"),
    ClauseType.IP_OWNERSHIP: ("intellectual property", "work product"),
    ClauseType.GOVERNING_LAW: ("governing law", "applicable law", "choice of law", "jurisdiction"),
    ClauseType.AUTO_RENEWAL: ("renew", "evergreen", "term extension"),
    ClauseType.NON_COMPETE: ("non-compet", "noncompet", "competitive"),
}


def type_from_heading(heading: str | None) -> ClauseType | None:
    """Deterministic type from a heading. None if no match or more than one type matches."""
    if not heading:
        return None
    h = heading.lower()
    hits = {t for t, stems in HEADING_HINTS.items() if any(s in h for s in stems)}
    return next(iter(hits)) if len(hits) == 1 else None

    
def split_numbered(text: str) -> list[str]:
    """Split on numbered sections ('1. ...'). Returns [] if no clear structure."""
    starts = [m.start() for m in _SECTION.finditer(text)]
    if len(starts) < 2:
        return []
    bounds = starts + [len(text)]
    parts = []
    for a, b in zip(bounds, bounds[1:]):
        seg = _SECTION.sub("", text[a:b], count=1).strip()
        if seg:
            parts.append(seg)
    return parts


def find_heading(segment: str) -> str | None:
    m = _HEADING.match(segment)
    return m.group(1) if m else None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def appears_in(clause_text: str, document: str) -> bool:
    """Guard against the LLM paraphrasing or inventing clause text."""
    return _norm(clause_text) in _norm(document)