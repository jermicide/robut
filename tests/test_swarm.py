from httpx import ConnectError

import pytest
from fastapi.testclient import TestClient

from robut_swarm_service import api
from robut_swarm_service.config import Settings
from robut_swarm_service.swarm import RoleAgentRunner, build_agent_runtime


@pytest.mark.asyncio
async def test_role_agent_runner_falls_back_on_retryable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = RoleAgentRunner(
        name="planner",
        instructions="plan",
        primary_model="primary",
        settings=Settings(),
        fallback_models=("fallback",),
    )
    calls: list[str] = []

    async def fake_run_with_model(self: RoleAgentRunner, model_name: str, prompt: str) -> str:
        calls.append(model_name)
        if model_name == "primary":
            raise ConnectError("offline")
        return "ok"

    monkeypatch.setattr(RoleAgentRunner, "_run_with_model", fake_run_with_model)

    result = await runner.run("test")

    assert result == "ok"
    assert calls == ["primary", "fallback"]


@pytest.mark.asyncio
async def test_role_agent_runner_does_not_mask_non_retryable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = RoleAgentRunner(
        name="planner",
        instructions="plan",
        primary_model="primary",
        settings=Settings(),
        fallback_models=("fallback",),
    )

    async def fake_run_with_model(self: RoleAgentRunner, model_name: str, prompt: str) -> str:
        raise ValueError("bad request")

    monkeypatch.setattr(RoleAgentRunner, "_run_with_model", fake_run_with_model)

    with pytest.raises(ValueError, match="bad request"):
        await runner.run("test")


def test_run_task_reports_role_models(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run_agent_task(*args: object, **kwargs: object) -> dict[str, object]:
        return {
            "stop_reason": "TERMINATE",
            "message_count": 1,
            "final_message": "done",
            "transcript": [{"type": "TextMessage", "source": "reviewer", "content": "done"}],
        }

    monkeypatch.setattr(api, "run_agent_task", fake_run_agent_task)
    client = TestClient(api.app)

    response = client.post("/api/agent/run", json={"task": "test task"})

    assert response.status_code == 200
    body = response.json()
    assert body["role_models"]["coder"] == "qwen2.5-coder"


@pytest.mark.asyncio
async def test_build_swarm_applies_turn_and_timeout_limits() -> None:
    settings = Settings(runtime_max_turns=7, runtime_timeout_seconds=9.5)

    runtime = build_agent_runtime(settings)

    assert runtime.max_turns == 7
    assert runtime.timeout_seconds == 9.5


def test_legacy_swarm_route_is_still_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run_agent_task(*args: object, **kwargs: object) -> dict[str, object]:
        return {
            "stop_reason": "pipeline_complete",
            "message_count": 1,
            "final_message": "done",
            "transcript": [{"type": "TextMessage", "source": "planner", "content": "done"}],
        }

    monkeypatch.setattr(api, "run_agent_task", fake_run_agent_task)
    client = TestClient(api.app)

    response = client.post("/api/swarm/run", json={"task": "legacy task"})

    assert response.status_code == 200