from httpx import ConnectError

import pytest
from fastapi.testclient import TestClient

from robut_swarm_service import api
from robut_swarm_service.config import Settings
from robut_swarm_service.swarm import ResilientModelClient, build_swarm


class FakeClient:
    def __init__(self, result: object | None = None, exc: Exception | None = None) -> None:
        self._result = result
        self._exc = exc

    async def create(self, *args: object, **kwargs: object) -> object:
        if self._exc is not None:
            raise self._exc
        return self._result

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_resilient_model_client_falls_back_on_retryable_error() -> None:
    client = ResilientModelClient(
        clients=[FakeClient(exc=ConnectError("offline")), FakeClient(result={"ok": True})],
        client_name="planner",
    )

    result = await client.create()

    assert result == {"ok": True}


@pytest.mark.asyncio
async def test_resilient_model_client_does_not_mask_non_retryable_error() -> None:
    client = ResilientModelClient(
        clients=[FakeClient(exc=ValueError("bad request")), FakeClient(result={"ok": True})],
        client_name="planner",
    )

    with pytest.raises(ValueError, match="bad request"):
        await client.create()


def test_run_task_reports_role_models(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run_swarm_task(*args: object, **kwargs: object) -> dict[str, object]:
        return {
            "stop_reason": "TERMINATE",
            "message_count": 1,
            "final_message": "done",
            "transcript": [{"type": "TextMessage", "source": "reviewer", "content": "done"}],
        }

    monkeypatch.setattr(api, "run_swarm_task", fake_run_swarm_task)
    client = TestClient(api.app)

    response = client.post("/api/swarm/run", json={"task": "test task"})

    assert response.status_code == 200
    body = response.json()
    assert body["role_models"]["coder"] == "qwen2.5-coder"


@pytest.mark.asyncio
async def test_build_swarm_applies_turn_and_timeout_limits() -> None:
    settings = Settings(swarm_max_turns=7, swarm_timeout_seconds=9.5)

    team, clients = build_swarm(settings)
    try:
        assert team._max_turns == 7
        assert team._termination_condition.__class__.__name__ == "OrTerminationCondition"
    finally:
        for client in clients:
            await client.close()