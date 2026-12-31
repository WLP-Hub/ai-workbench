"""API-level tests: routes + error mapping with a faked ModelManager backend.

TestClient is used as a context manager so all requests (and background pull
tasks) share one event loop; the lifespan-built manager is replaced by a fake.
"""

import time

import pytest
from fastapi.testclient import TestClient

from tests.fakes import FakeLaunchd, FakeOllamaClient, make_manager, make_settings, model_entry
from workbench import main


@pytest.fixture
def client_factory(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "get_settings", lambda: make_settings(tmp_path))
    clients: list[TestClient] = []

    def make(*, ollama=None, launchd=None) -> TestClient:
        app = main.create_app()
        client = TestClient(app)
        client.__enter__()  # run lifespan with tmp settings
        real_manager = app.state.model_manager
        client.portal.call(real_manager.aclose)
        app.state.model_manager = make_manager(
            tmp_path,
            client=ollama or FakeOllamaClient(),
            launchd=launchd or FakeLaunchd(loaded=True, pid=None, state="spawn scheduled"),
        )
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def test_service_status_external_conflict(client_factory):
    client = client_factory()
    response = client.get("/api/models/service")
    assert response.status_code == 200
    body = response.json()
    assert body["ownership"] == "external"
    assert body["conflict"] is True


def test_service_start_conflict_error_shape(client_factory):
    client = client_factory()
    response = client.post("/api/models/service/start")
    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "conflict"
    assert "桌面" in body["error"]["message"]


def test_models_list(client_factory):
    ollama = FakeOllamaClient(
        models=[model_entry("qwen3:8b", 5.03),
                model_entry("bge-m3:latest", 0.44, family="bert", families=["bert"])],
        resident=[{"name": "qwen3:8b", "size": int(5.03e9), "size_vram": int(5.03e9)}],
    )
    client = client_factory(ollama=ollama)
    response = client.get("/api/models")
    assert response.status_code == 200
    models = response.json()
    assert len(models) == 2
    big = next(m for m in models if m["name"] == "qwen3:8b")
    assert big["is_large"] is True
    assert big["resident"] is not None
    embed = next(m for m in models if m["name"] == "bge-m3:latest")
    assert embed["is_embedding"] is True


def test_delete_requires_confirm(client_factory):
    ollama = FakeOllamaClient(models=[model_entry("qwen3:4b", 2.5)])
    client = client_factory(ollama=ollama)
    response = client.post("/api/models/delete", json={"name": "qwen3:4b"})
    assert response.status_code == 400
    response = client.post("/api/models/delete", json={"name": "qwen3:4b", "confirm": True})
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_load_guard_conflict(client_factory):
    ollama = FakeOllamaClient(
        models=[model_entry("qwen3:8b", 5.03)],
        resident=[{"name": "qwen2.5-coder:7b", "size": int(4.68e9)}],
    )
    client = client_factory(ollama=ollama)
    response = client.post("/api/models/load", json={"name": "qwen3:8b"})
    assert response.status_code == 409
    assert response.json()["error"]["details"]["resident_large"] == ["qwen2.5-coder:7b"]


def test_pull_lifecycle_and_sse(client_factory):
    ollama = FakeOllamaClient(
        pull_events=[
            {"status": "downloading", "total": 100, "completed": 50},
            {"status": "success", "total": 100, "completed": 100},
        ]
    )
    client = client_factory(ollama=ollama)
    response = client.post("/api/models/pull", json={"name": "qwen3:4b"})
    assert response.status_code == 202
    job_id = response.json()["id"]

    state = None
    for _ in range(40):
        state = client.get(f"/api/models/pulls/{job_id}").json()
        if state["status"] != "running":
            break
        time.sleep(0.05)
    assert state["status"] == "succeeded"
    assert state["progress"]["percent"] == 100.0

    events = client.get(f"/api/models/pulls/{job_id}/events")
    assert events.status_code == 200
    assert events.headers["content-type"].startswith("text/event-stream")
    assert "data:" in events.text
    assert '"succeeded"' in events.text


def test_pull_cancel(client_factory):
    ollama = FakeOllamaClient(pull_block=True)
    client = client_factory(ollama=ollama)
    job_id = client.post("/api/models/pull", json={"name": "qwen3:4b"}).json()["id"]
    response = client.post(f"/api/models/pulls/{job_id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    response = client.post(f"/api/models/pulls/{job_id}/cancel")
    assert response.status_code == 409


def test_audit_endpoint(client_factory):
    ollama = FakeOllamaClient(models=[model_entry("qwen3:4b", 2.5)])
    client = client_factory(ollama=ollama)
    client.post("/api/models/unload", json={"name": "qwen3:4b"})
    response = client.get("/api/models/audit", params={"limit": 5})
    assert response.status_code == 200
    events = response.json()
    assert any(e["action"] == "model.unload" for e in events)


def test_sse_unknown_job_404(client_factory):
    client = client_factory()
    response = client.get("/api/models/pulls/nonexistent/events")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_health_still_ok(client_factory):
    client = client_factory()
    assert client.get("/api/health").json()["status"] == "ok"