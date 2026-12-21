import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.graph.builder import build_graph
from app.ingest import load_document
from app.llm import get_llm

path = Path(sys.argv[1] if len(sys.argv) > 1 else "data/sample_contract.txt")
graph = build_graph(get_llm(), require_approval=False)
result = graph.invoke(
    {"review_id": "demo", "document_text": load_document(path)},
    config={"max_concurrency": 1},
)
print(result["report"])
print("attempts per clause:", result["attempts"])