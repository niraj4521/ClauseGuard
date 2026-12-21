import logging
import sqlite3
import tempfile
import uuid
from functools import lru_cache
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, UploadFile
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from app.graph.builder import build_graph
from app.ingest import IngestError, load_document
from app.llm import get_llm
from app.schemas import HumanDecision
from app.store import ReviewStore

log = logging.getLogger("clauseguard")
app = FastAPI(title="ClauseGuard", version="0.1.0")

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
DATA_DIR = Path("data")
ALLOWED_CHECKPOINT_TYPES = [
    ("app.schemas", "ClauseType"),
    ("app.schemas", "Clause"),
    ("app.schemas", "RiskLevel"),
    ("app.schemas", "Finding"),
    ("app.schemas", "Verdict"),
    ("app.schemas", "Critique"),
    ("app.schemas", "HumanDecision"),
]


@lru_cache
def get_graph():
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DATA_DIR / "checkpoints.db", check_same_thread=False)
    serde = JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_CHECKPOINT_TYPES)
    return build_graph(get_llm(), checkpointer=SqliteSaver(conn, serde=serde))


@lru_cache
def get_store() -> ReviewStore:
    DATA_DIR.mkdir(exist_ok=True)
    return ReviewStore(str(DATA_DIR / "reviews.db"))


def _config(review_id: str) -> dict:
    return {"configurable": {"thread_id": review_id}, "max_concurrency": 1}


def _extract_text(data: bytes, suffix: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"upload{suffix}"
        path.write_bytes(data)
        try:
            return load_document(path)
        except IngestError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except Exception:
            raise HTTPException(status_code=422, detail="Could not read the document.")


def _sync_status(graph, store: ReviewStore, review_id: str) -> None:
    snap = graph.get_state(_config(review_id))
    values = snap.values
    decision = values.get("human_decision")
    if snap.next:
        store.set_status(review_id, "awaiting_approval")
    elif values.get("error"):
        store.set_status(review_id, "failed", values["error"])
    elif values.get("report"):
        store.set_status(review_id, "completed")
    elif decision and not decision.approved:
        store.set_status(review_id, "rejected")
    else:
        store.set_status(review_id, "failed", "Review ended without a report.")


def _run(graph, store: ReviewStore, review_id: str, graph_input) -> None:
    try:
        graph.invoke(graph_input, _config(review_id))
        _sync_status(graph, store, review_id)
    except Exception as exc:
        log.exception("review %s failed", review_id)
        store.set_status(review_id, "failed", f"{type(exc).__name__}: {exc}"[:300])


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/reviews", status_code=202)
async def create_review(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    graph=Depends(get_graph),
    store: ReviewStore = Depends(get_store),
) -> dict:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 5 MB).")
    text = _extract_text(data, Path(file.filename or "").suffix.lower())

    review_id = uuid.uuid4().hex
    store.create(review_id, file.filename)
    background.add_task(
        _run, graph, store, review_id, {"review_id": review_id, "document_text": text}
    )
    return {"review_id": review_id, "status": "running"}


@app.get("/reviews/{review_id}")
def get_review(
    review_id: str,
    graph=Depends(get_graph),
    store: ReviewStore = Depends(get_store),
) -> dict:
    row = store.get(review_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Review not found.")
    out = dict(row)
    if row["status"] == "awaiting_approval":
        tasks = graph.get_state(_config(review_id)).tasks
        out["pending"] = tasks[0].interrupts[0].value if tasks and tasks[0].interrupts else None
    elif row["status"] in ("completed", "rejected"):
        values = graph.get_state(_config(review_id)).values
        decision = values.get("human_decision")
        out["report"] = values.get("report")
        out["decision"] = decision.model_dump() if decision else None
    return out


@app.post("/reviews/{review_id}/decision", status_code=202)
def decide(
    review_id: str,
    decision: HumanDecision,
    background: BackgroundTasks,
    graph=Depends(get_graph),
    store: ReviewStore = Depends(get_store),
) -> dict:
    if store.get(review_id) is None:
        raise HTTPException(status_code=404, detail="Review not found.")
    if not store.transition(review_id, "awaiting_approval", "running"):
        raise HTTPException(status_code=409, detail="Review is not awaiting approval.")
    background.add_task(_run, graph, store, review_id, Command(resume=decision.model_dump()))
    return {"review_id": review_id, "status": "running"}