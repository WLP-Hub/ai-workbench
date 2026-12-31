"""API tests for runs/tools/agents/gateway/dashboard and auth middleware."""

import time

import pytest
from fastapi.testclient import TestClient

from tests.fakes import FakeGateway, make_settings
from workbench import main
from workbench.services.orchestrator.service import OrchestratorService


@pytest.fixture
def api(tmp_path, monkeypatch):
    settings = make_settings(tmp_path, tool_allowed_hosts=["api.example.com"])
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    app = main.create_app()
    client = TestClient(app)
    client.__enter__()
    # Swap in a fake-backed gateway/orchestrator; keep real stores/tools/agents.
    real_gateway = app.state.gateway
    real_orchestrator = app.state.orchestrator
    client.portal.call(real_orchestrator.aclose)
    client.portal.call(real_gateway.aclose)
    fake = FakeGateway()
    app.state.gateway = fake
    app.state.orchestrator = OrchestratorService(
        settings, fake, app.state.run_store, app.state.tools, app.state.agents
    )
    yield client, app, settings
    client.__exit__(None, None, None)


def wait_terminal(client, run_id, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] in {"succeeded", "failed", "cancelled"}:
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish in time")


def test_run_create_and_events(api):
    client, _, _ = api
    response = client.post("/api/runs", json={"goal": "写一份本地模型简报"})
    assert response.status_code == 202
    run_id = response.json()["id"]
    run = wait_terminal(client, run_id)
    assert run["status"] == "succeeded"
    assert "最终交付" in run["result"]
    events = client.get(f"/api/runs/{run_id}/events")
    assert events.status_code == 200
    assert events.headers["content-type"].startswith("text/event-stream")
    assert "run.finished" in events.text
    assert "run.status" in events.text


def test_run_unknown_404(api):
    client, _, _ = api
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/runs/nope/events").status_code == 404


def test_tools_whitelist_and_builtin(api):
    client, _, _ = api
    response = client.post("/api/tools", json={
        "name": "bad_tool", "url": "http://evil.example.net/x", "method": "GET",
    })
    assert response.status_code == 400
    response = client.post("/api/tools", json={
        "name": "probe", "url": "http://api.example.com/x", "method": "POST",
        "description": "测试接口",
    })
    assert response.status_code == 201
    assert response.json()["requires_approval"] is True
    response = client.post("/api/tools/probe/test", json={"args": {}})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "approval_required"
    response = client.post("/api/tools/calculator/test", json={"args": {"expression": "6*7"}})
    assert response.status_code == 200
    assert response.json()["value"] == 42.0
    response = client.post("/api/tools/calculator/test",
                           json={"args": {"expression": "__import__('os')"}})
    assert response.status_code == 400
    assert client.delete("/api/tools/calculator").status_code == 400
    assert client.delete("/api/tools/probe").status_code == 200


def test_agents_list_and_update(api):
    client, _, _ = api
    response = client.get("/api/agents")
    assert response.status_code == 200
    roles = {a["role"] for a in response.json()}
    assert {"researcher", "analyst", "writer", "coder"} <= roles
    response = client.put("/api/agents/writer", json={"group": "fast"})
    assert response.status_code == 200
    assert response.json()["group"] == "fast"
    assert client.put("/api/agents/ghost", json={"group": "fast"}).status_code == 404


def test_gateway_status_and_dashboard(api):
    client, _, _ = api
    response = client.get("/api/gateway/status")
    assert response.status_code == 200
    assert response.json()["provider"] == "fake"
    response = client.get("/api/dashboard")
    assert response.status_code == 200
    body = response.json()
    assert "service" in body and "models" in body and "runs" in body and "usage" in body


def test_auth_middleware(tmp_path, monkeypatch):
    settings = make_settings(tmp_path, auth_token="secret-token")
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    app = main.create_app()
    with TestClient(app) as client:
        assert client.get("/api/models/service").status_code == 401
        assert client.get("/api/health").status_code == 200  # public
        response = client.get("/api/models/service",
                              headers={"Authorization": "Bearer secret-token"})
        assert response.status_code == 200
        response = client.get("/api/models/service", params={"token": "secret-token"})
        assert response.status_code == 200
        response = client.get("/api/models/service",
                              headers={"Authorization": "Bearer wrong"})
        assert response.status_code == 401