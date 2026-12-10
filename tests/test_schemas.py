from pathlib import Path

import pytest
from pydantic import ValidationError

from app.graph.state import merge_dicts
from app.ingest import IngestError, load_document
from app.schemas import FindingDraft, RiskLevel

def test_confidence_must_be_between_0_and_1():
    with pytest.raises(ValidationError):
        FindingDraft(
            matched_flag_numbers=[], meets_preferred_position=False,
            issue="x", explanation="y", confidence=1.5,
        )


def test_merge_dicts_replaces_same_key():
    merged = merge_dicts({"c1": "old", "c2": "keep"}, {"c1": "new"})
    assert merged == {"c1": "new", "c2": "keep"}


def test_merge_dicts_handles_none():
    assert merge_dicts(None, {"a": 1}) == {"a": 1}


def test_load_txt():
    text = load_document(Path("data/sample_contract.txt"))
    assert "Termination" in text


def test_rejects_unsupported_type(tmp_path):
    f = tmp_path / "x.exe"
    f.write_text("hi")
    with pytest.raises(IngestError):
        load_document(f)