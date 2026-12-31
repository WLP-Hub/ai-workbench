from fastapi.testclient import TestClient

from workbench.main import app


def test_health() -> None:
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "workbench-backend"
    assert "version" in body


def test_root() -> None:
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    content_type = response.headers["content-type"]
    if content_type.startswith("application/json"):
        # Dev mode without a built frontend: JSON info endpoint.
        assert response.json()["health"] == "/api/health"
    else:
        # Built frontend present: static SPA hosting.
        assert "text/html" in content_type