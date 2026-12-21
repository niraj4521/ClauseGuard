"""Usage: python -m eval.run_eval [--cases eval/cases.json] [--min-agreement 0.7]"""
import argparse
import json
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.graph.builder import build_graph
from app.ingest import load_document
from app.llm import get_llm


def norm(s: str) -> str:
    return " ".join(s.split()).lower()


def find_clause(start: str, clauses):
    key = norm(start)
    return next((c for c in clauses if norm(c.text).startswith(key)), None)


def git_commit() -> str:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--", ".", ":(exclude)eval/results"], text=True
        ).strip()
        return f"{sha}+dirty" if dirty else sha
    except Exception:
        return "unknown"


def evaluate(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    graph = build_graph(get_llm(), require_approval=False)
    rows, docs = [], []
    for case in cases:
        t0 = time.perf_counter()
        result, error = {}, None
        try:
            text = load_document(Path(case["file"]))
            result = graph.invoke(
                {"review_id": "eval", "document_text": text},
                config={"max_concurrency": 1},
            )
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:200]
        docs.append({
            "file": case["file"], "split": case["split"],
            "seconds": round(time.perf_counter() - t0, 1),
            "error": error or result.get("error"),
        })
        clauses = result.get("clauses", [])
        for exp in case["clauses"]:
            c = find_clause(exp["starts_with"], clauses)
            f = result.get("findings", {}).get(c.id) if c else None
            rows.append({
                "file": case["file"], "split": case["split"], "start": exp["starts_with"],
                "expected_type": exp["expected_type"], "expected_risk": exp["expected_risk"],
                "found": c is not None,
                "pred_type": c.clause_type.value if c else None,
                "pred_risk": f.risk.value if f else None,
                "attempts": result.get("attempts", {}).get(c.id) if c else None,
            })
    return rows, docs


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    found = [r for r in rows if r["found"]]
    high = [r for r in rows if r["expected_risk"] == "high"]
    return {
        "n_clauses": n,
        "extraction_recall": round(len(found) / n, 3) if n else None,
        "type_accuracy": round(sum(r["pred_type"] == r["expected_type"] for r in found) / len(found), 3) if found else None,
        "risk_agreement": round(sum(r["pred_risk"] == r["expected_risk"] for r in rows) / n, 3) if n else None,
        "high_risk_recall": round(sum(r["pred_risk"] == "high" for r in high) / len(high), 3) if high else None,
        "missed_high": [
            f'{r["file"]}: {r["start"]} (predicted {r["pred_risk"]})'
            for r in high if r["pred_risk"] != "high"
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="eval/cases.json")
    ap.add_argument("--min-agreement", type=float, default=0.0,
                    help="exit 1 if heldout (else overall) risk agreement is below this")
    args = ap.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    rows, docs = evaluate(cases)

    by_split = defaultdict(list)
    for r in rows:
        by_split[r["split"]].append(r)
    summaries = {s: summarize(rs) for s, rs in by_split.items()}
    summaries["overall"] = summarize(rows)

    s = get_settings()
    meta = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "commit": git_commit(), "model": s.ollama_model, "num_ctx": s.ollama_num_ctx,
    }
    print(f"\nmodel={meta['model']} ctx={meta['num_ctx']} commit={meta['commit']}")
    for name, sm in summaries.items():
        print(f"\n[{name}] {json.dumps(sm, indent=2)}")
    print("\nMismatches:")
    for r in rows:
        if r["pred_risk"] != r["expected_risk"] or r["pred_type"] != r["expected_type"]:
            print(f'  {r["file"]} | {r["start"]} | type {r["expected_type"]}->{r["pred_type"]} '
                  f'| risk {r["expected_risk"]}->{r["pred_risk"]}')
    print("\nLatency:", [(d["file"], d["seconds"]) for d in docs])

    out_dir = Path("eval/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.json"
    out.write_text(json.dumps({"meta": meta, "summaries": summaries, "docs": docs, "rows": rows}, indent=2))
    print(f"\nSaved {out}")

    gate = summaries.get("heldout", summaries["overall"])["risk_agreement"] or 0.0
    return 1 if gate < args.min_agreement else 0


if __name__ == "__main__":
    sys.exit(main())