import re

_SECTION = re.compile(r"(?m)^[ \t]*(\d{1,2})[.)][ \t]+")
_HEADING = re.compile(r"^([A-Z][A-Za-z\-/ ]{2,40})\.\s")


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