import sys
from pathlib import Path

from app.graph.builder import build_graph
from app.ingest import load_document
from app.llm import get_llm

path = Path(sys.argv[1])
result = build_graph(get_llm(), require_approval=False).invoke(
    {"review_id": "inspect", "document_text": load_document(path)},
    config={"max_concurrency": 1},
)
for c in result["clauses"]:
    f, k = result["findings"][c.id], result["critiques"][c.id]
    print(
        f"{c.id} {c.clause_type.value:<16} {f.risk.value:<6} "
        f"flags={f.matched_red_flags} meets={f.meets_preferred_position} "
        f"attempts={result['attempts'][c.id]}"
    )
    print(f"    critic: {k.verdict.value} grounded={k.is_grounded} | {k.feedback}")