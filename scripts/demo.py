"""End-to-end API demo against a running ClauseGuard server.

Usage:
    python -m scripts.demo [contract_path] [--url http://127.0.0.1:8000] [--reject]
"""

import argparse
import os
import sys
import time
from pathlib import Path

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a full ClauseGuard API demo.")
    parser.add_argument("path", nargs="?", default="data/sample_contract.txt")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--reject", action="store_true", help="Reject instead of approving")
    parser.add_argument("--timeout", type=int, default=240, help="Max seconds to wait")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    contract = Path(args.path)
    if not contract.exists():
        print(f"File not found: {contract}")
        return 1

    base = args.url.rstrip("/")
    headers = {}
    if api_key := os.environ.get("DEMO_API_KEY"):
        headers["X-API-Key"] = api_key

    with httpx.Client(base_url=base, timeout=30.0) as client:
        health = client.get("/health").json()
        ready = client.get("/ready").json()
        print(f"Health: {health} | Ready: {ready}")

        with contract.open("rb") as fh:
            resp = client.post(
                "/reviews",
                headers=headers,
                files={"file": (contract.name, fh, "text/plain")},
            )
        resp.raise_for_status()
        review_id = resp.json()["review_id"]
        print(f"Created review: {review_id}")

        deadline = time.monotonic() + args.timeout
        while True:
            data = client.get(f"/reviews/{review_id}", headers=headers).json()
            status = data["status"]
            print(f"  status={status}")
            if status in ("awaiting_approval", "failed"):
                break
            if time.monotonic() > deadline:
                print("Timed out waiting for awaiting_approval.")
                return 1
            time.sleep(2)

        if data["status"] == "failed":
            print(f"Review failed: {data.get('error')}")
            return 1

        pending = data["pending"]
        print("Summary:", pending["summary"], "| needs_attention:", pending["needs_attention"])

        approved = not args.reject
        dec = client.post(
            f"/reviews/{review_id}/decision",
            headers=headers,
            json={"approved": approved, "comment": "demo script decision"},
        )
        dec.raise_for_status()
        print(f"Submitted decision: approved={approved}")

        while True:
            final = client.get(f"/reviews/{review_id}", headers=headers).json()
            if final["status"] in ("completed", "rejected", "failed"):
                break
            if time.monotonic() > deadline:
                print("Timed out waiting for final status.")
                return 1
            time.sleep(1)

        print(f"Final status: {final['status']}")
        if final.get("report"):
            print("\n" + final["report"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
