# ClauseGuard

ClauseGuard is an LLM-powered contract risk review service and pipeline built with **FastAPI**, **LangGraph**, **LangChain**, and **Pydantic**. It ingests contracts (`.txt`, `.pdf`, `.docx`), extracts and classifies clauses, evaluates each clause against a YAML legal playbook using an assessor + independent critic loop, computes risk deterministically in code, pauses for human-in-the-loop (HITL) approval, and compiles a Markdown risk report.

---

## What Has Been Built So Far

### 1. Document Ingestion & Clause Parsing

- **Multi-format ingestion** ([`app/ingest.py`](app/ingest.py)): Reads `.txt`, `.pdf` (`pypdf`), and `.docx` (`python-docx`), normalizes whitespace, and enforces non-empty text within `MAX_CHARS = 20_000`.
- **Clause splitting & verification** ([`app/clauses.py`](app/clauses.py)):
  - `split_numbered()` deterministically splits contracts with numbered sections (`1. ...`, `2. ...`), `find_heading()` extracts clause headings, and `type_from_heading()` maps unambiguous heading stems (`HEADING_HINTS`) directly to a `ClauseType` before falling back to the LLM.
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
- **Typed Pydantic schemas** ([`app/schemas.py`](app/schemas.py)): Strict models for `ClauseDraft`/`Clause`, `ClauseLabels`/`ClauseExtraction`, `FindingDraft`/`Finding`, `CriticDraft`/`Critique`, `PlaybookRule`, and `HumanDecision`.

### 3. LangGraph Review Pipeline, HITL Approval & Deterministic Scoring

- **Parent Graph** ([`app/graph/builder.py`](app/graph/builder.py), [`app/graph/state.py`](app/graph/state.py), [`app/graph/nodes.py`](app/graph/nodes.py)):

  ```text
  START ─▶ extract_clauses ──(error)──▶ END
                 │
                 └─ fan_out (LangGraph Send per clause)
                       ▼
                 review_clause (per-clause subgraph)
                       ▼
                 human_approval ──(interrupt; approved=False)──▶ END
                       │
                       └─(approved=True)──▶ compile_report ─▶ END
  ```

  - Numbered contracts use `type_from_heading()` for unambiguous headings and only send remaining sections to `ClauseLabels` (aligned by `SectionLabel.section`); unnumbered contracts fall back to `ClauseExtraction` filtered through `appears_in()`.
  - `human_approval` calls LangGraph `interrupt(approval_payload(state))` (unless `require_approval=False`), surfacing clauses flagged by `needs_attention()` (unverified by the critic or `confidence < 0.6`).
- **Per-Clause Subgraph** ([`app/graph/clause_graph.py`](app/graph/clause_graph.py)):

  ```text
  START ─▶ assess ─▶ critic ──(REVISE and attempts < MAX_ATTEMPTS)──▶ assess (with feedback)
                        │
                        └─(APPROVED or attempts == MAX_ATTEMPTS)──▶ END
  ```

  - `assess` outputs structured evidence (`FindingDraft`), never a raw LLM risk label.
  - `critic` runs an independent second review (`CriticDraft`) without seeing the first finding.
- **Deterministic Scoring & Reconciliation** ([`app/graph/scoring.py`](app/graph/scoring.py)):
  - `resolve_flags()` drops invented flag numbers outside the playbook rule.
  - `derive_risk()` assigns `medium` if no playbook rule exists (`has_rule=False`), `high` if any red flag matched, `low` if preferred position is met, and `medium` otherwise.
  - `reconcile()` compares assessor vs. critic flags, catches contradictions (e.g., matched flags with `meets_preferred_position=True` or `"No issue found"`), sanitizes/truncates reviewer notes, and derives the `Critique` verdict.
  - `escalate()` takes the union of matched and missed flags on the final attempt (`MAX_ATTEMPTS = 2`) to fail toward caution.
- **Markdown Report Builder** ([`app/graph/report.py`](app/graph/report.py)):
  - Sorts findings by severity (`high` → `medium` → `low`) and `clause_id`, includes risk counts, issue/explanation, suggested revisions, confidence, and tags unverified findings with `[UNVERIFIED]`.

### 4. FastAPI Service & SQLite Persistence

- **API Endpoints** ([`app/main.py`](app/main.py)):
  - `GET /health` — health check (`{"status": "ok"}`).
  - `POST /reviews` — accepts multipart file upload (`.txt`, `.pdf`, `.docx`, max 5 MB), extracts text, creates a review record, starts the graph in `BackgroundTasks`, and returns `202` with `{"review_id": ..., "status": "running"}`.
  - `GET /reviews/{review_id}` — returns review status; includes `pending` findings when `awaiting_approval`, or `report` + `decision` when `completed` or `rejected`.
  - `POST /reviews/{review_id}/decision` — accepts `HumanDecision` (`{"approved": bool, "comment": str | None}`), atomically transitions `awaiting_approval` → `running` (returning `409` otherwise), and resumes the paused graph via `Command(resume=...)`.
- **Persistence** ([`app/main.py`](app/main.py), [`app/store.py`](app/store.py)):
  - `SqliteSaver` (`data/checkpoints.db`) persists LangGraph execution and interrupt checkpoints per `thread_id`.
  - `ReviewStore` (`data/reviews.db`) tracks review lifecycle status (`running`, `awaiting_approval`, `completed`, `rejected`, `failed`) with atomic compare-and-set transitions.

### 5. CLI Scripts, Evaluation Harness & Offline Test Suite

- Helper scripts in [`scripts/`](scripts/) for smoke-testing LLM calls, clause extraction, full contract review, and per-clause critic inspection.
- Evaluation harness in [`eval/`](eval/) ([`eval/run_eval.py`](eval/run_eval.py), [`eval/cases.json`](eval/cases.json)) with `tuning`, `security`, `dev`, and `heldout2` splits, tracking extraction recall, type accuracy, risk agreement, high-risk recall, and `missed_high`.
- 42 unit, graph, and API tests in [`tests/`](tests/) using `ScriptedLLM` and `InMemorySaver` (no live LLM calls required).

---

## Project Structure

```text
ClauseGuard/
├── app/
│   ├── clauses.py              # Numbered section splitter, heading parser, appears_in guard
│   ├── config.py               # Pydantic Settings loaded from .env
│   ├── ingest.py               # .txt / .pdf / .docx loader & validation
│   ├── llm.py                  # Single LLM factory (get_llm)
│   ├── main.py                 # FastAPI app (/health, /reviews, /reviews/{id}/decision)
│   ├── schemas.py              # Pydantic models & enums
│   ├── store.py                # SQLite ReviewStore for review status tracking
│   ├── graph/
│   │   ├── builder.py          # Parent StateGraph with Send fan-out & HITL interrupt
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
│   ├── test_api.py             # FastAPI endpoint & lifecycle tests (TestClient)
│   ├── test_extract.py         # Clause splitting, extraction, and playbook tests
│   ├── test_graph.py           # Subgraph retry/escalation, HITL pause/resume, & full graph tests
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

Create a `.env` file in the repository root if overriding defaults (settings are read by [`app/config.py`](app/config.py) and [`app/llm.py`](app/llm.py)):

```env
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen3:4b
OLLAMA_NUM_CTX=8192
OLLAMA_NUM_PREDICT=2048
# OLLAMA_API_KEY=your_api_key_here  # optional, only for Ollama Cloud
```

> `get_llm()` in [`app/llm.py`](app/llm.py) is the single place where the LLM client (`ChatOllama`) is constructed, making it straightforward to swap providers or point `OLLAMA_BASE_URL` at a local Ollama instance (`http://localhost:11434`).

---

## Usage

### Run the FastAPI server

```powershell
uvicorn app.main:app --reload
```

Interactive API docs are available at `http://127.0.0.1:8000/docs`.

### Run CLI scripts

Run scripts as modules from the repository root with `.venv` active so `app` is on `sys.path`:

```powershell
# 1) Verify LLM + structured output connectivity
python -m scripts.smoke_test

# 2) Test clause extraction only (uses data/sample_contract.txt)
python -m scripts.try_extract

# 3) Run full review without HITL pause and print Markdown report
python -m scripts.try_review
python -m scripts.try_review data/fair_contract.txt > fair_report.txt

# 4) Inspect per-clause findings, attempts, and critic verdicts
python -m scripts.inspect_review data/sample_contract.txt
```

---

## Running Tests & Eval

`pytest.ini` configures `testpaths = tests` and `pythonpath = .`. All 42 tests use mocked/scripted LLMs and run offline:

```powershell
pytest -q
```

To run the end-to-end evaluation against your configured Ollama model:

```powershell
python -m eval.run_eval
```

---

## Troubleshooting

- **`RuntimeError` mentioning a checkpointer or `thread_id`**: `interrupt()` was reached without a checkpointer/thread ID. In the API, graphs come from `get_graph()` with `SqliteSaver` and `thread_id`. In standalone scripts that don't use a checkpointer, pass `require_approval=False` to `build_graph(...)` (as in [`scripts/try_review.py`](scripts/try_review.py)).
- **`AttributeError` on `.interrupts` or `.tasks` in `get_review`**: Newer/older `langgraph` versions can shape `StateSnapshot` differently. Check `pip show langgraph` (pinned to `langgraph==1.2.25` in [`requirements.txt`](requirements.txt)) and adjust the task/interrupt lookup in [`app/main.py`](app/main.py) if needed.
- **Warnings about unregistered or unsafe types while checkpointing Pydantic models**: `get_graph()` in [`app/main.py`](app/main.py) passes `JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_CHECKPOINT_TYPES)` to `SqliteSaver` so `app.schemas` models (`Clause`, `ClauseType`, `Finding`, `RiskLevel`, `Critique`, `Verdict`, `HumanDecision`) deserialize without warnings. If you add new state types to checkpoints, add them to `ALLOWED_CHECKPOINT_TYPES`.
- **`Form data requires "python-multipart"`**: Install `python-multipart` (`pip install python-multipart`; included in [`requirements.txt`](requirements.txt)).
- **Review status stuck on `running`**: Check the `uvicorn` terminal for a traceback (such as Ollama not running or a request timeout). Handled exceptions inside `_run` flip the status to `failed` with the error message.
- **Two uploads at once are slow**: Expected when running against a single local GPU / Ollama server serving one model call at a time (`_config()` in [`app/main.py`](app/main.py) also uses `max_concurrency: 1`).

---

## Known Limitations

- **No authentication or rate limiting yet** (planned for a later hardening phase).
- **No stale-job recovery**: If the server dies mid-run, any in-flight review stays in `running` status.
- **Reject ends the review**: Rejecting at `human_approval` marks the review `rejected` without generating a report; re-running assessments with human feedback is future work.
- **In-process background execution**: Reviews run inside the FastAPI web process via `BackgroundTasks`; moving to a dedicated job queue is the upgrade path for production traffic.
- **Long documents & benchmarking**: Single-pass ingestion caps documents at `20_000` chars (chunked extraction and CUAD evaluation remain future work).
