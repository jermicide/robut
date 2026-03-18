from fastapi.testclient import TestClient

from robut_swarm_service.api import app
from robut_swarm_service.config import get_settings


def test_healthz() -> None:
    settings = get_settings()
    client = TestClient(app)

    response = client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["role_models"]["planner"] == settings.planner_model
    assert body["fallback_models"] == settings.fallback_model_list()
