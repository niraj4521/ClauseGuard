from functools import lru_cache
from pathlib import Path

import yaml

from app.schemas import ClauseType, PlaybookRule

RULES_PATH = Path(__file__).parent / "rules.yaml"


@lru_cache
def load_rules() -> tuple[PlaybookRule, ...]:
    data = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
    return tuple(PlaybookRule(**r) for r in data["rules"])


def get_rule(clause_type: ClauseType) -> PlaybookRule | None:
    """Deterministic lookup by clause type. None for 'other' / unknown."""
    return next((r for r in load_rules() if r.clause_type == clause_type), None)