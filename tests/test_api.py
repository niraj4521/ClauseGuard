import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.graph.builder import build_graph
from app.main import app, get_graph, get_store
from app.schemas import (
    ClauseLabels, ClauseType, CriticDraft, FindingDraft, Verdict,
)
from app.store import ReviewStore
from tests.test_graph import ScriptedLLM, critique, finding

DOC = b"AGREEMENT\n\n1. Liability. Unlimited liability.\n\n2. Payment. Pay in 90 days.\n"

from pydantic import SecretStr

from app.config import Settings, get_settings
from app.limits import SlidingWindowLimiter
from app.main import app, get_graph, get_limiter, get_store


@pytest.fixture
def client(tmp_path):
    llm = ScriptedLLM({
        ClauseLabels: [ClauseLabels(labels=[])],
        FindingDraft: [finding()],
        CriticDraft: [critique(Verdict.APPROVED)],
    })
    graph = build_graph(llm, checkpointer=InMemorySaver())
    store = ReviewStore(str(tmp_path / "reviews.db"))
    app.dependency_overrides[get_graph] = lambda: graph
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    app.dependency_overrides[get_limiter] = lambda: SlidingWindowLimiter(100)
    yield TestClient(app)
    app.dependency_overrides.clear()


def upload(client, name="c.txt", data=DOC):
    return client.post("/reviews", files={"file": (name, data, "text/plain")})


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_full_lifecycle_approve(client):
    r = upload(client)
    assert r.status_code == 202
    rid = r.json()["review_id"]

    body = client.get(f"/reviews/{rid}").json()
    assert body["status"] == "awaiting_approval"
    assert len(body["pending"]["findings"]) == 2

    assert client.post(f"/reviews/{rid}/decision", json={"approved": True}).status_code == 202
    body = client.get(f"/reviews/{rid}").json()
    assert body["status"] == "completed"
    assert "Contract Risk Report" in body["report"]


def test_reject_flow(client):
    rid = upload(client).json()["review_id"]
    client.post(f"/reviews/{rid}/decision", json={"approved": False, "comment": "no"})
    body = client.get(f"/reviews/{rid}").json()
    assert body["status"] == "rejected"
    assert not body["report"]


def test_second_decision_is_rejected(client):
    rid = upload(client).json()["review_id"]
    client.post(f"/reviews/{rid}/decision", json={"approved": True})
    assert client.post(f"/reviews/{rid}/decision", json={"approved": True}).status_code == 409


def test_decision_on_unknown_review_is_404(client):
    assert client.post("/reviews/nope/decision", json={"approved": True}).status_code == 404
    assert client.get("/reviews/nope").status_code == 404


def test_unsupported_file_type_is_422(client):
    assert upload(client, name="x.exe", data=b"hi").status_code == 422


def test_invalid_decision_body_is_422(client):
    rid = upload(client).json()["review_id"]
    assert client.post(f"/reviews/{rid}/decision", json={"comment": "x"}).status_code == 422

FILES = {"file": ("c.txt", DOC, "text/plain")}


def test_api_key_enforced_when_configured(client):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, demo_api_key=SecretStr("s3cret")
    )
    assert client.post("/reviews", files=FILES).status_code == 401
    assert client.post("/reviews", files=FILES, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.post("/reviews", files=FILES, headers={"X-API-Key": "s3cret"}).status_code == 202
    assert client.get("/health").status_code == 200  # liveness stays open


def test_empty_api_key_leaves_endpoints_open(client):
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, demo_api_key=SecretStr("")
    )
    assert client.post("/reviews", files=FILES).status_code == 202


def test_rate_limit_returns_429(client):
    limiter = SlidingWindowLimiter(1)
    app.dependency_overrides[get_limiter] = lambda: limiter
    assert client.post("/reviews", files=FILES).status_code == 202
    assert client.post("/reviews", files=FILES).status_code == 429


def test_busy_server_returns_503(client):
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, max_active_reviews=0)
    assert client.post("/reviews", files=FILES).status_code == 503