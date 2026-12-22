import logging
import secrets
import sqlite3
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import httpx
from fastapi import (
    BackgroundTasks, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile,
)
from fastapi.responses import JSONResponse
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from app.config import Settings, get_settings
from app.graph.builder import build_graph
from app.ingest import IngestError, load_document
from app.limits import SlidingWindowLimiter
from app.llm import get_llm
from app.logging_config import configure_logging, log_event
from app.schemas import HumanDecision
from app.store import ReviewStore

log = logging.getLogger("clauseguard")
configure_logging(get_settings().log_level)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
DATA_DIR = Path("data")


@lru_cache
def get_graph():
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DATA_DIR / "checkpoints.db", check_same_thread=False)
    return build_graph(get_llm(), checkpointer=SqliteSaver(conn))


@lru_cache
def get_store() -> ReviewStore:
    DATA_DIR.mkdir(exist_ok=True)
    return ReviewStore(str(DATA_DIR / "reviews.db"))


@lru_cache
def get_limiter() -> SlidingWindowLimiter:
    return SlidingWindowLimiter(get_settings().rate_limit_per_hour)


@asynccontextmanager
async def lifespan(_: FastAPI):
    stale = get_store().fail_stale_running()
    if stale:
        log_event(log, "stale_reviews_failed", logging.WARNING, count=stale)
    yield


app = FastAPI(title="ClauseGuard", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def access_log(request: Request, call_next):
    t0 = time.perf_counter()
    response = await call_next(request)
    log_event(
        log, "http_request", method=request.method, path=request.url.path,
        status=response.status_code, ms=round((time.perf_counter() - t0) * 1000),
    )
    return response


def require_api_key(
    x_api_key: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    expected = settings.demo_api_key
    if expected is None or not expected.get_secret_value():  # local development: open
        return
    if not x_api_key or not secrets.compare_digest(
        x_api_key.encode(), expected.get_secret_value().encode()
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")


def enforce_rate_limit(request: Request, limiter: SlidingWindowLimiter = Depends(get_limiter)) -> None:
    # Behind a reverse proxy this would be the proxy's IP; use a trusted forwarded header there.
    ip = request.client.host if request.client else "unknown"
    if not limiter.allow(ip):
        raise HTTPException(
            status_code=429, detail="Rate limit exceeded. Try again later.",
            headers={"Retry-After": "3600"},
        )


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
    t0 = time.perf_counter()
    try:
        graph.invoke(graph_input, _config(review_id))
        _sync_status(graph, store, review_id)
    except Exception as exc:
        log.exception("review_failed", extra={"ctx": {"review_id": review_id}})
        store.set_status(review_id, "failed", f"{type(exc).__name__}: {exc}"[:300])
    row = store.get(review_id) or {}
    log_event(
        log, "review_run_finished", review_id=review_id,
        status=row.get("status"), seconds=round(time.perf_counter() - t0, 1),
    )


@app.get("/health")
def health() -> dict:
    """Liveness: the process is up."""
    return {"status": "ok"}


@app.get("/ready")
def ready(settings: Settings = Depends(get_settings), store: ReviewStore = Depends(get_store)):
    """Readiness: dependencies are reachable."""
    checks: dict[str, str] = {}
    try:
        store.ping()
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
    try:
        headers = {}
        if settings.ollama_api_key:
            headers["Authorization"] = f"Bearer {settings.ollama_api_key.get_secret_value()}"
        httpx.get(f"{settings.ollama_base_url}/api/tags", headers=headers, timeout=2).raise_for_status()
        checks["llm"] = "ok"
    except Exception:
        checks["llm"] = "unreachable"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse(
        status_code=200 if ok else 503,
        content={"status": "ready" if ok else "not_ready", "checks": checks},
    )


@app.post(
    "/reviews", status_code=202,
    dependencies=[Depends(require_api_key), Depends(enforce_rate_limit)],
)
async def create_review(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    graph=Depends(get_graph),
    store: ReviewStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> dict:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 5 MB).")
    text = _extract_text(data, Path(file.filename or "").suffix.lower())

    review_id = uuid.uuid4().hex
    if not store.try_create(review_id, file.filename, settings.max_active_reviews):
        raise HTTPException(
            status_code=503, detail="Server is busy. Try again shortly.",
            headers={"Retry-After": "60"},
        )
    log_event(log, "review_created", review_id=review_id, chars=len(text))
    background.add_task(
        _run, graph, store, review_id, {"review_id": review_id, "document_text": text}
    )
    return {"review_id": review_id, "status": "running"}


@app.get("/reviews/{review_id}", dependencies=[Depends(require_api_key)])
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


@app.post("/reviews/{review_id}/decision", status_code=202, dependencies=[Depends(require_api_key)])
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
    log_event(log, "decision_received", review_id=review_id, approved=decision.approved)
    background.add_task(_run, graph, store, review_id, Command(resume=decision.model_dump()))
    return {"review_id": review_id, "status": "running"}