from pathlib import Path

from app.graph.nodes import make_extract_clauses
from app.ingest import load_document
from app.llm import get_llm

text = load_document(Path("data/sample_contract.txt"))
node = make_extract_clauses(get_llm())
for c in node({"document_text": text})["clauses"]:
    print(c.id, c.clause_type.value, "|", c.text[:70])