from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

from agent_framework.openai import OpenAIChatClient
from httpx import ConnectError, ReadTimeout
from openai import APIConnectionError, APITimeoutError, InternalServerError

from .config import Settings


@dataclass
class RoleAgentRunner:
    """Run a single Agent Framework agent with local model fallback."""

    name: str
    instructions: str
    primary_model: str
    settings: Settings
    fallback_models: tuple[str, ...]

    def candidate_models(self) -> list[str]:
        models = [self.primary_model]
        for fallback_model in self.fallback_models:
            if fallback_model not in models:
                models.append(fallback_model)
        return models

    async def _run_with_model(self, model_name: str, prompt: str) -> str:
        client = OpenAIChatClient(
            model_id=model_name,
            api_key=self.settings.ollama_api_key,
            base_url=self.settings.ollama_base_url,
        )
        agent = client.as_agent(
            name=self.name,
            instructions=self.instructions,
            default_options={
                "temperature": self.settings.model_temperature,
                "max_tokens": self.settings.model_max_tokens,
            },
        )

        async with agent:
            response = await agent.run(prompt)

        return response.text.strip() if response.text else str(response).strip()

    async def run(self, prompt: str) -> str:
        last_error: Exception | None = None
        for model_name in self.candidate_models():
            try:
                return await self._run_with_model(model_name, prompt)
            except Exception as exc:  # noqa: BLE001
                if not _is_retryable_backend_error(exc):
                    raise
                last_error = exc
        raise RuntimeError(f"All model backends failed for {self.name}: {last_error}")


@dataclass(frozen=True)
class SwarmRuntime:
    planner: RoleAgentRunner
    specialist: RoleAgentRunner
    coder: RoleAgentRunner
    reviewer: RoleAgentRunner
    max_turns: int
    timeout_seconds: float


def _is_retryable_backend_error(exc: Exception) -> bool:
    retryable_types = (APIConnectionError, APITimeoutError, InternalServerError, ConnectError, ReadTimeout)
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, retryable_types):
            return True
        current = current.__cause__
    return False


def build_role_agent(settings: Settings, *, name: str, model_name: str, instructions: str) -> RoleAgentRunner:
    return RoleAgentRunner(
        name=name,
        instructions=instructions,
        primary_model=model_name,
        settings=settings,
        fallback_models=tuple(settings.fallback_model_list()),
    )


def build_swarm(settings: Settings) -> SwarmRuntime:
    return SwarmRuntime(
        planner=build_role_agent(
            settings,
            name="planner",
            model_name=settings.planner_model,
            instructions=(
                "You are the planner. When asked to choose a worker, return strict JSON with keys role and objective. "
                "When asked to produce the final answer, return only the user-facing answer."
            ),
        ),
        specialist=build_role_agent(
            settings,
            name="specialist",
            model_name=settings.specialist_model,
            instructions=(
                "You are the specialist. Produce a strong direct draft answer for the user's request. "
                "Do not mention internal roles, review steps, or orchestration details."
            ),
        ),
        coder=build_role_agent(
            settings,
            name="coder",
            model_name=settings.coder_model,
            instructions=(
                "You are the coder. Produce the best technical draft for the user's request. "
                "Do not mention internal roles, review steps, or orchestration details."
            ),
        ),
        reviewer=build_role_agent(
            settings,
            name="reviewer",
            model_name=settings.reviewer_model,
            instructions=(
                "You are the reviewer. Review the draft. Reply with APPROVED: followed by a concise reason if it is good enough, "
                "or REVISE: followed by concrete fixes if it needs work."
            ),
        ),
        max_turns=settings.runtime_max_turns,
        timeout_seconds=settings.runtime_timeout_seconds,
    )


def build_agent_runtime(settings: Settings) -> SwarmRuntime:
    return build_swarm(settings)


def _parse_worker_plan(plan_text: str, task: str) -> tuple[str, str]:
    try:
        parsed = json.loads(plan_text)
    except json.JSONDecodeError:
        parsed = {}

    role = parsed.get("role") if isinstance(parsed, dict) else None
    objective = parsed.get("objective") if isinstance(parsed, dict) else None

    if role not in {"specialist", "coder"}:
        lowered_task = task.lower()
        role = "coder" if any(keyword in lowered_task for keyword in ["code", "bug", "fix", "patch", "test", "api", "script"]) else "specialist"

    if not isinstance(objective, str) or not objective.strip():
        objective = task.strip()

    return role, objective.strip()


def _transcript_message(source: str, content: str) -> dict[str, Any]:
    return {"type": "TextMessage", "source": source, "content": content}


async def run_swarm_task(task: str, settings: Settings) -> dict[str, Any]:
    runtime = build_swarm(settings)
    transcript: list[dict[str, Any]] = [_transcript_message("user", task)]
    effective_max_turns = max(runtime.max_turns, 4)
    revision_budget = max(0, (effective_max_turns - 4) // 2)

    try:
        async with asyncio.timeout(runtime.timeout_seconds):
            planner_prompt = (
                "Choose the best worker for this task and return strict JSON only.\n"
                'Use role="coder" for implementation, debugging, tests, patches, or technical diagnostics.\n'
                'Use role="specialist" for explanation, synthesis, planning, or general content work.\n\n'
                f"User task:\n{task}"
            )
            plan_text = await runtime.planner.run(planner_prompt)
            transcript.append(_transcript_message("planner", plan_text))

            worker_role, worker_objective = _parse_worker_plan(plan_text, task)
            worker = runtime.coder if worker_role == "coder" else runtime.specialist

            worker_prompt = (
                f"User task:\n{task}\n\n"
                f"Planner objective:\n{worker_objective}\n\n"
                "Produce the best draft response for the user."
            )
            draft_text = await worker.run(worker_prompt)
            transcript.append(_transcript_message(worker_role, draft_text))

            review_prompt = (
                f"User task:\n{task}\n\n"
                f"Draft response:\n{draft_text}"
            )
            review_text = await runtime.reviewer.run(review_prompt)
            transcript.append(_transcript_message("reviewer", review_text))

            while review_text.startswith("REVISE:") and revision_budget > 0:
                revised_prompt = (
                    f"User task:\n{task}\n\n"
                    f"Previous draft:\n{draft_text}\n\n"
                    f"Reviewer feedback:\n{review_text}\n\n"
                    "Produce a revised draft that addresses the reviewer feedback."
                )
                draft_text = await worker.run(revised_prompt)
                transcript.append(_transcript_message(worker_role, draft_text))

                review_prompt = (
                    f"User task:\n{task}\n\n"
                    f"Revised draft response:\n{draft_text}"
                )
                review_text = await runtime.reviewer.run(review_prompt)
                transcript.append(_transcript_message("reviewer", review_text))
                revision_budget -= 1

            final_prompt = (
                f"User task:\n{task}\n\n"
                f"Worker role used: {worker_role}\n"
                f"Final draft:\n{draft_text}\n\n"
                f"Reviewer feedback:\n{review_text}\n\n"
                "Return the final user-facing answer only. Do not mention internal roles, review steps, or the orchestration process."
            )
            final_message = await runtime.planner.run(final_prompt)
            transcript.append(_transcript_message("planner", final_message))

        return {
            "stop_reason": "pipeline_complete",
            "message_count": len(transcript),
            "final_message": final_message,
            "transcript": transcript,
        }
    except TimeoutError as exc:
        raise RuntimeError(f"Swarm execution timed out after {runtime.timeout_seconds} seconds") from exc


async def run_agent_task(task: str, settings: Settings) -> dict[str, Any]:
    return await run_swarm_task(task=task, settings=settings)
