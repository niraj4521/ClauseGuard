# ClauseGuard

ClauseGuard is an LLM-powered contract risk review pipeline built with **LangGraph**, **LangChain**, and **Pydantic**. It ingests contracts (`.txt`, `.pdf`, `.docx`), extracts and classifies clauses, evaluates each clause against a YAML legal playbook using an assessor + independent critic loop, computes risk deterministically in code, and compiles a structured Markdown risk report.

---

## What Has Been Built So Far

### 1. Document Ingestion & Clause Parsing

- **Multi-format ingestion** ([`app/ingest.py`](app/ingest.py)): Reads `.txt`, `.pdf` (`pypdf`), and `.docx` (`python-docx`), normalizes whitespace, and enforces non-empty text within `MAX_CHARS = 20_000`.
- **Clause splitting & verification** ([`app/clauses.py`](app/clauses.py)):
  - `split_numbered()` deterministically splits contracts with numbered sections (`1. ...`, `2. ...`), and `find_heading()` extracts clause headings.
  - `appears_in()` verifies that LLM-extracted clauses appear verbatim (modulo whitespace/case) in the source document to guard against paraphrasing or hallucinated clauses.

### 2. Playbook & Schemas

- **YAML Playbook** ([`app/playbook/rules.yaml`](app/playbook/rules.yaml), [`app/playbook/store.py`](app/playbook/store.py)): Defines 9 playbook rules with preferred positions and numbered red flags:
  - `R-TERM` (`termination`)
  - `R-LIAB` (`liability`)
  - `R-INDEM` (`indemnification`)
  - `R-PAY` (`payment`)
  - `R-CONF` (`confidentiality`)
  - `R-IP` (`ip_ownership`)
  - `R-LAW` (`governing_law`)
  - `R-RENEW` (`auto_renewal`)
  - `R-NONC` (`non_compete`)
  - Clauses classified as `other` fall back to general contract-risk judgment (`get_rule` returns `None`).
- **Typed Pydantic schemas** ([`app/schemas.py`](app/schemas.py)): Strict contracts for `ClauseDraft`/`Clause`, `ClauseLabels`/`ClauseExtraction`, `FindingDraft`/`Finding`, `CriticDraft`/`Critique`, `PlaybookRule`, and `HumanDecision`.

### 3. LangGraph Review Pipeline & Deterministic Scoring

- **Parent Graph** ([`app/graph/builder.py`](app/graph/builder.py), [`app/graph/state.py`](app/graph/state.py), [`app/graph/nodes.py`](app/graph/nodes.py)):

  ```text
  START ─▶ extract_clauses ──(error)──▶ END
                 │
                 └─ fan_out (LangGraph Send per clause)
                       ▼
                 review_clause (per-clause subgraph)
                       ▼
                 compile_report ─▶ END
  ```

  - Numbered contracts take the fast labeling path (`ClauseLabels`); unnumbered contracts fall back to `ClauseExtraction` filtered through `appears_in()`.
- **Per-Clause Subgraph** ([`app/graph/clause_graph.py`](app/graph/clause_graph.py)):

  ```text
  START ─▶ assess ─▶ critic ──(REVISE and attempts < MAX_ATTEMPTS)──▶ assess (with feedback)
                        │
                        └─(APPROVED or attempts == MAX_ATTEMPTS)──▶ END
  ```

  - `assess` outputs structured evidence (`FindingDraft`), never a raw LLM risk label.
  - `critic` runs an independent second review (`CriticDraft`) without seeing the first finding.
- **Deterministic Scoring & Reconciliation** ([`app/graph/scoring.py`](app/graph/scoring.py)):
  - `resolve_flags()` drops any invented flag numbers outside the playbook rule.
  - `derive_risk()` assigns `high` if any red flag matched, `low` if preferred position is met, and `medium` otherwise.
  - `reconcile()` compares assessor vs. critic flags, catches contradictions (e.g., matched flags with `meets_preferred_position=True` or `"No issue found"`), sanitizes/truncates reviewer notes, and derives the `Critique` verdict.
  - `escalate()` takes the union of matched and missed flags on the final attempt (`MAX_ATTEMPTS = 2`) to fail toward caution.
- **Markdown Report Builder** ([`app/graph/report.py`](app/graph/report.py)):
  - Groups/sorts findings by severity (`high` → `medium` → `low`) and `clause_id`, includes risk counts, matched issue/explanation, suggested revisions, confidence, and flags unverified findings with `[UNVERIFIED]`.

### 4. CLI Scripts & Offline Test Suite

- Helper scripts in [`scripts/`](scripts/) for smoke-testing LLM calls, clause extraction, full contract review, and per-clause critic inspection.
- 29 unit and graph tests in [`tests/`](tests/) using `ScriptedLLM` (no live API calls required).

---

## Project Structure

```text
ClauseGuard/
├── app/
│   ├── clauses.py              # Numbered section splitter, heading parser, appears_in guard
│   ├── config.py               # Pydantic Settings loaded from .env
│   ├── ingest.py               # .txt / .pdf / .docx loader & validation
│   ├── llm.py                  # Single LLM factory (get_llm)
│   ├── schemas.py              # Pydantic models & enums
│   ├── graph/
│   │   ├── builder.py          # Parent StateGraph with Send fan-out
│   │   ├── clause_graph.py     # Per-clause assess -> critic subgraph
│   │   ├── nodes.py            # extract_clauses node
│   │   ├── report.py           # Markdown report compiler
│   │   ├── scoring.py          # resolve_flags, derive_risk, reconcile, escalate
│   │   └── state.py            # ReviewState & merge_dicts reducer
│   └── playbook/
│       ├── rules.yaml          # Playbook rules & red flags
│       └── store.py            # Cached YAML rule loader & lookup
├── data/
│   ├── fair_contract.txt       # Balanced sample contract
│   └── sample_contract.txt     # Risk-heavy sample contract
├── scripts/
│   ├── inspect_review.py       # Print per-clause risk, flags, attempts, and critic feedback
│   ├── smoke_test.py           # Test basic + structured LLM calls
│   ├── try_extract.py          # Run clause extraction on sample_contract.txt
│   └── try_review.py           # Run full review graph and print Markdown report
├── tests/
│   ├── test_extract.py         # Clause splitting, extraction, and playbook tests
│   ├── test_graph.py           # Subgraph retry/escalation & full graph tests
│   ├── test_schemas.py         # Schema validation, state reducer, and ingest tests
│   └── test_scoring.py         # Flag resolution, risk policy, reconcile, escalate tests
├── pytest.ini
└── requirements.txt
```

---

## Setup

### 1. Create and activate a virtual environment

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure environment variables

Create a `.env` file in the repository root (settings are read by [`app/config.py`](app/config.py) and [`app/llm.py`](app/llm.py)):

```env
OLLAMA_API_KEY=your_api_key_here
OLLAMA_MODEL=gpt-oss:120b
OLLAMA_BASE_URL=https://ollama.com
```

> `get_llm()` in [`app/llm.py`](app/llm.py) is the single place where the LLM client (`ChatOllama`) is constructed, making it straightforward to swap providers or point `OLLAMA_BASE_URL` at a local Ollama instance (`http://localhost:11434`).

---

## Usage

Run scripts as modules from the repository root with `.venv` active so `app` is on `sys.path`:

```powershell
# 1) Verify LLM + structured output connectivity
python -m scripts.smoke_test

# 2) Test clause extraction only (uses data/sample_contract.txt)
python -m scripts.try_extract

# 3) Run full review and print Markdown report (defaults to data/sample_contract.txt)
python -m scripts.try_review
python -m scripts.try_review data/fair_contract.txt > fair_report.txt

# 4) Inspect per-clause findings, attempts, and critic verdicts
python -m scripts.inspect_review data/sample_contract.txt
```

---

## Running Tests

`pytest.ini` configures `testpaths = tests` and `pythonpath = .`. All tests use mocked/scripted LLMs and run offline:

```powershell
pytest -q
```

---

## Planned Next Steps

- **Human-in-the-Loop & API layer**: FastAPI endpoints (`POST /reviews`, `GET /reviews/{id}`, `POST /reviews/{id}/decision`) backed by a LangGraph `checkpointer` and interrupt/resume flow using `HumanDecision` in [`app/schemas.py`](app/schemas.py) and [`ReviewState`](app/graph/state.py).
- **Long-document support**: Chunked clause extraction for contracts exceeding single-pass size limits.
- **Benchmarking**: Clause extraction and risk-label evaluation against contracts such as the CUAD dataset.
