"""End-to-end API tests. They need the real stack (fastapi, psycopg and Postgres with pgvector),
so they run in CI and are skipped where those are missing."""
import importlib.util
import os
import time
import uuid

import pytest

def _have(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ValueError, ImportError):  # replaced by a stub in tests/conftest.py
        return False


if not all(_have(m) for m in ("fastapi", "psycopg", "httpx")) or not os.getenv("DATABASE_URL"):
    pytest.skip("needs fastapi, httpx, psycopg and DATABASE_URL", allow_module_level=True)

from fastapi.testclient import TestClient

from app.main import app
from app.services import llm


class FakeProvider:
    def embed(self, texts):
        return [[1.0] + [0.0] * 767 for _ in texts]

    def generate(self, system, prompt, schema=None):
        from app.schemas import Extraction
        if schema is Extraction:
            return Extraction(components=[], relationships=[])
        raise llm.LLMError("not needed")

    def stream(self, *a, **k):
        yield from ()

    def describe_image(self, *a, **k):
        return "diagram"


@pytest.fixture()
def client():
    llm.set_provider(FakeProvider())
    with TestClient(app) as c:
        yield c
    llm.set_provider(None)


def headers():
    return {"X-Workspace-Id": str(uuid.uuid4())}


def test_health_and_stats(client):
    assert client.get("/api/health").json()["database"] is True
    assert "counts" in client.get("/api/stats").json()


def test_sample_loads_a_map_and_is_idempotent(client):
    h = headers()
    assert client.post("/api/samples/load", headers=h).json()["added"] == 4
    assert client.post("/api/samples/load", headers=h).json()["added"] == 0
    graph = client.get("/api/architecture", headers=h).json()
    assert len(graph["nodes"]) >= 15 and any(e["inferred"] for e in graph["edges"])


def test_map_edits_survive_and_conflicts_are_rejected(client):
    h = headers()
    client.post("/api/samples/load", headers=h)
    nodes = {n["name"]: n["id"] for n in client.get("/api/architecture", headers=h).json()["nodes"]}
    assert client.post("/api/architecture/components", json={"name": "Auth Service", "type": "service"}, headers=h).status_code == 409
    new = client.post("/api/architecture/components", json={"name": "Search", "type": "service"}, headers=h).json()["id"]
    assert client.post("/api/architecture/relationships", headers=h,
                       json={"source": new, "target": nodes["Redis"], "relationship": "reads_from"}).status_code == 201
    assert client.patch(f"/api/architecture/components/{nodes['Twilio']}", json={"name": "Twilio SMS"}, headers=h).status_code == 200
    assert client.delete(f"/api/architecture/components/{nodes['Stripe API']}", headers=h).status_code == 204
    names = {n["name"] for n in client.get("/api/architecture", headers=h).json()["nodes"]}
    assert {"Search", "Twilio SMS"} <= names and "Stripe API" not in names


def test_upload_unchanged_is_skipped_and_changed_becomes_version_2(client):
    h = headers()
    files = lambda body: {"files": ("notes.md", body, "text/markdown")}
    first = client.post("/api/documents/upload", files=files(b"# A\nThe Gateway calls Auth."), headers=h).json()
    for _ in range(50):
        docs = client.get("/api/documents", headers=h).json()["documents"]
        if all(d["status"] in ("ready", "failed") for d in docs):
            break
        time.sleep(0.2)
    again = client.post("/api/documents/upload", files=files(b"# A\nThe Gateway calls Auth."), headers=h).json()
    assert again["documents"] == [] and "unchanged" in again["unchanged"][0]
    changed = client.post("/api/documents/upload", files=files(b"# A\nThe Gateway calls Billing."), headers=h).json()
    assert changed["documents"][0]["version"] == 2 and first["documents"][0]["version"] == 1


def test_workspaces_are_isolated(client):
    a, b = headers(), headers()
    client.post("/api/samples/load", headers=a)
    assert client.get("/api/architecture", headers=b).json()["nodes"] == []


def test_share_round_trip_and_rejects_junk(client):
    made = client.post("/api/share", json={"kind": "answer", "query": "q", "response": {}}).json()
    assert client.get(f"/api/share/{made['id']}").json()["kind"] == "answer"
    assert client.post("/api/share", json={"kind": "other"}).status_code == 400
    assert client.get("/api/share/nope").status_code == 404


def test_rate_limit_returns_429(client):
    from app import config
    h = headers()
    codes = [client.post("/api/chat/query", json={"query": "x", "history": []}, headers=h).status_code
             for _ in range(config.RATE_CHAT_PER_MIN + 2)]
    assert 429 in codes


def test_connector_rejects_unknown_source_and_bad_host(client):
    assert client.post("/api/connectors/ftp", json={"url": "https://x.example.com"}, headers=headers()).status_code == 404
    assert client.post("/api/connectors/github", json={"url": "https://gitlab.com/o/r"}, headers=headers()).status_code == 400
