from fastapi.testclient import TestClient

from robut_swarm_service.api import app


def test_healthz() -> None:
    client = TestClient(app)

    response = client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["role_models"]["planner"] == "llama3.3:70b"
    assert "qwen2.5-coder" in body["fallback_models"]
