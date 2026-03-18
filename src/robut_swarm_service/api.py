from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .config import get_settings
from .swarm import run_agent_task


class AgentTaskRequest(BaseModel):
    task: str = Field(min_length=1, description="The user task to run through the agent runtime")
    context: dict[str, Any] | None = Field(default=None, description="Optional structured context appended to the task")


class HealthResponse(BaseModel):
    status: str
    app_name: str
    environment: str
    backend_url: str
    role_models: dict[str, str]
    fallback_models: list[str]


class AgentTaskResponse(BaseModel):
    status: str
    role_models: dict[str, str]
    stop_reason: str | None
    message_count: int
    final_message: Any
    transcript: list[dict[str, Any]]


settings = get_settings()
app = FastAPI(title=settings.app_name)


@app.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        environment=settings.app_env,
        backend_url=settings.ollama_base_url,
        role_models=settings.role_models(),
        fallback_models=settings.fallback_model_list(),
    )


@app.post("/api/agent/run", response_model=AgentTaskResponse)
@app.post("/api/swarm/run", response_model=AgentTaskResponse, include_in_schema=False)
async def run_task(request: AgentTaskRequest) -> AgentTaskResponse:
    task = request.task.strip()
    if request.context:
        serialized_context = json.dumps(request.context, indent=2, sort_keys=True)
        task = f"{task}\n\nAdditional context:\n{serialized_context}"

    try:
        result = await run_agent_task(task=task, settings=settings)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Agent execution failed: {exc}") from exc

    return AgentTaskResponse(
        status="ok",
        role_models=settings.role_models(),
        stop_reason=result["stop_reason"],
        message_count=result["message_count"],
        final_message=result["final_message"],
        transcript=result["transcript"],
    )
