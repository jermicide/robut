from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from autogen_agentchat.agents import AssistantAgent
from autogen_agentchat.conditions import TextMentionTermination, TimeoutTermination
from autogen_agentchat.teams import Swarm
from autogen_ext.models.openai import OpenAIChatCompletionClient
from httpx import ConnectError, ReadTimeout
from openai import APIConnectionError, APITimeoutError, InternalServerError

from .config import Settings


def _model_info() -> dict[str, Any]:
    return {
        "vision": False,
        "function_calling": True,
        "json_output": False,
        "family": "unknown",
        "structured_output": True,
    }


class ResilientModelClient:
    """Try configured local backends on transient transport failures only."""

    def __init__(self, clients: list[OpenAIChatCompletionClient], client_name: str) -> None:
        if not clients:
            raise ValueError("At least one model client is required")
        self._clients = clients
        self._client_name = client_name

    @property
    def model_info(self) -> Any:
        return self._clients[0].model_info

    @property
    def capabilities(self) -> Any:
        return self._clients[0].capabilities

    async def create(self, *args: Any, **kwargs: Any) -> Any:
        last_error: Exception | None = None
        for client in self._clients:
            try:
                return await client.create(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                if not _is_retryable_backend_error(exc):
                    raise
                last_error = exc
                continue
        raise RuntimeError(f"All model backends failed for {self._client_name}: {last_error}")

    async def create_stream(self, *args: Any, **kwargs: Any) -> Any:
        last_error: Exception | None = None
        for client in self._clients:
            try:
                return await client.create_stream(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                if not _is_retryable_backend_error(exc):
                    raise
                last_error = exc
                continue
        raise RuntimeError(f"All model backends failed for {self._client_name}: {last_error}")

    def count_tokens(self, *args: Any, **kwargs: Any) -> int:
        return self._clients[0].count_tokens(*args, **kwargs)

    def remaining_tokens(self, *args: Any, **kwargs: Any) -> int:
        return self._clients[0].remaining_tokens(*args, **kwargs)

    def actual_usage(self) -> Any:
        return self._clients[0].actual_usage()

    def total_usage(self) -> Any:
        return self._clients[0].total_usage()

    async def close(self) -> None:
        for client in self._clients:
            await client.close()


def _build_single_openai_client(settings: Settings, model_name: str, base_url: str, api_key: str) -> OpenAIChatCompletionClient:
    return OpenAIChatCompletionClient(
        model=model_name,
        base_url=base_url,
        api_key=api_key,
        timeout=settings.request_timeout_seconds,
        temperature=settings.model_temperature,
        max_tokens=settings.model_max_tokens,
        parallel_tool_calls=False,
        model_info=_model_info(),
    )


def _is_retryable_backend_error(exc: Exception) -> bool:
    retryable_types = (APIConnectionError, APITimeoutError, InternalServerError, ConnectError, ReadTimeout)
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, retryable_types):
            return True
        current = current.__cause__
    return False


def build_model_client(settings: Settings, primary_model: str) -> ResilientModelClient:
    clients: list[OpenAIChatCompletionClient] = [
        _build_single_openai_client(
            settings=settings,
            model_name=primary_model,
            base_url=settings.ollama_base_url,
            api_key=settings.ollama_api_key,
        )
    ]

    local_fallbacks = settings.fallback_model_list()
    for fallback_model in local_fallbacks:
        if fallback_model != primary_model:
            clients.append(
                _build_single_openai_client(
                    settings=settings,
                    model_name=fallback_model,
                    base_url=settings.ollama_base_url,
                    api_key=settings.ollama_api_key,
                )
            )

    return ResilientModelClient(clients=clients, client_name=primary_model)


def build_swarm(settings: Settings) -> tuple[Swarm, list[ResilientModelClient]]:
    planner_client = build_model_client(settings, settings.planner_model)
    specialist_client = build_model_client(settings, settings.specialist_model)
    coder_client = build_model_client(settings, settings.coder_model)
    reviewer_client = build_model_client(settings, settings.reviewer_model)

    planner = AssistantAgent(
        "planner",
        model_client=planner_client,
        handoffs=["specialist", "coder"],
        system_message=(
            "You are the planner. Choose the most suitable agent for each step, keep handoffs intentional, and "
            "make at most one transfer_* call in a single response. Delegate implementation or drafting work to "
            "either the specialist or coder, not both. When the reviewer confirms the answer is ready, respond to the "
            "user with the final answer and end your response with the exact token TERMINATE. Do not hand off again "
            "after reviewer approval."
        ),
    )

    specialist = AssistantAgent(
        "specialist",
        model_client=specialist_client,
        handoffs=["reviewer"],
        system_message=(
            "You are the specialist. Produce the best direct answer for the user's request, keep it concrete, and "
            "make at most one transfer_* call in a single response. When you have a complete draft, handoff only to "
            "the reviewer."
        ),
    )

    coder = AssistantAgent(
        "coder",
        model_client=coder_client,
        handoffs=["reviewer"],
        system_message=(
            "You are the coder. Implement technical changes, provide commands, patches, and diagnostics with precision, "
            "and make at most one transfer_* call in a single response. When your work is ready, handoff only to the reviewer."
        ),
    )

    reviewer = AssistantAgent(
        "reviewer",
        model_client=reviewer_client,
        handoffs=["planner"],
        system_message=(
            "You are the reviewer. Check the draft for correctness, missing details, and weak assumptions. "
            "Make at most one transfer_* call in a single response. If the draft is good enough, handoff to the planner "
            "with a concise approval note so it can produce the final answer and TERMINATE. If not, handoff to the "
            "planner with concrete fixes so it can decide the next worker."
        ),
    )

    termination = TextMentionTermination("TERMINATE", sources=["planner"]) | TimeoutTermination(settings.swarm_timeout_seconds)
    clients = [planner_client, specialist_client, coder_client, reviewer_client]
    return Swarm(
        [planner, specialist, coder, reviewer],
        termination_condition=termination,
        max_turns=settings.swarm_max_turns,
    ), clients


def _serialize_content(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_serialize_content(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _serialize_content(item) for key, item in value.items()}
    if hasattr(value, "model_dump"):
        return _serialize_content(value.model_dump(mode="json"))
    if hasattr(value, "__dict__"):
        return {key: _serialize_content(item) for key, item in vars(value).items() if not key.startswith("_")}
    return str(value)


def serialize_message(message: Any) -> dict[str, Any]:
    payload = {
        "type": getattr(message, "type", message.__class__.__name__),
        "source": getattr(message, "source", None),
        "content": _serialize_content(getattr(message, "content", None)),
    }
    target = getattr(message, "target", None)
    if target is not None:
        payload["target"] = target
    return payload


def _final_text_from_result(result: Any) -> str:
    if not result.messages:
        return ""
    content = getattr(result.messages[-1], "content", "")
    return content if isinstance(content, str) else str(content)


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


async def _run_agent_turn(agent: AssistantAgent, prompt: str) -> str:
    result = await agent.run(task=prompt)
    return _final_text_from_result(result).strip()


def _transcript_message(source: str, content: str) -> dict[str, Any]:
    return {"type": "TextMessage", "source": source, "content": content}


async def run_swarm_task(task: str, settings: Settings) -> dict[str, Any]:
    planner_client = build_model_client(settings, settings.planner_model)
    specialist_client = build_model_client(settings, settings.specialist_model)
    coder_client = build_model_client(settings, settings.coder_model)
    reviewer_client = build_model_client(settings, settings.reviewer_model)
    clients = [planner_client, specialist_client, coder_client, reviewer_client]

    planner = AssistantAgent(
        "planner",
        model_client=planner_client,
        system_message=(
            "You are the planner. Choose exactly one worker role for the task: specialist or coder. "
            "Return strict JSON only with keys role and objective."
        ),
    )
    specialist = AssistantAgent(
        "specialist",
        model_client=specialist_client,
        system_message=(
            "You are the specialist. Produce a strong direct draft answer for the user's request. "
            "Do not mention internal roles, handoffs, or process."
        ),
    )
    coder = AssistantAgent(
        "coder",
        model_client=coder_client,
        system_message=(
            "You are the coder. Produce the best technical draft for the user's request. "
            "Do not mention internal roles, handoffs, or process."
        ),
    )
    reviewer = AssistantAgent(
        "reviewer",
        model_client=reviewer_client,
        system_message=(
            "You are the reviewer. Review the draft. Reply with APPROVED: followed by a concise reason if it is good enough, "
            "or REVISE: followed by concrete fixes if it needs work."
        ),
    )

    transcript: list[dict[str, Any]] = [_transcript_message("user", task)]
    try:
        planner_prompt = (
            "Choose the best worker for this task and return strict JSON only.\n"
            "Use role=\"coder\" for implementation, debugging, tests, patches, or technical diagnostics.\n"
            "Use role=\"specialist\" for explanation, synthesis, planning, or general content work.\n\n"
            f"User task:\n{task}"
        )
        plan_text = await _run_agent_turn(planner, planner_prompt)
        transcript.append(_transcript_message("planner", plan_text))

        worker_role, worker_objective = _parse_worker_plan(plan_text, task)
        worker = coder if worker_role == "coder" else specialist

        worker_prompt = (
            f"User task:\n{task}\n\n"
            f"Planner objective:\n{worker_objective}\n\n"
            "Produce the best draft response for the user."
        )
        draft_text = await _run_agent_turn(worker, worker_prompt)
        transcript.append(_transcript_message(worker_role, draft_text))

        review_prompt = (
            f"User task:\n{task}\n\n"
            f"Draft response:\n{draft_text}"
        )
        review_text = await _run_agent_turn(reviewer, review_prompt)
        transcript.append(_transcript_message("reviewer", review_text))

        if review_text.startswith("REVISE:"):
            revised_prompt = (
                f"User task:\n{task}\n\n"
                f"Previous draft:\n{draft_text}\n\n"
                f"Reviewer feedback:\n{review_text}\n\n"
                "Produce a revised draft that addresses the reviewer feedback."
            )
            draft_text = await _run_agent_turn(worker, revised_prompt)
            transcript.append(_transcript_message(worker_role, draft_text))

            review_prompt = (
                f"User task:\n{task}\n\n"
                f"Revised draft response:\n{draft_text}"
            )
            review_text = await _run_agent_turn(reviewer, review_prompt)
            transcript.append(_transcript_message("reviewer", review_text))

        final_prompt = (
            f"User task:\n{task}\n\n"
            f"Worker role used: {worker_role}\n"
            f"Final draft:\n{draft_text}\n\n"
            f"Reviewer feedback:\n{review_text}\n\n"
            "Return the final user-facing answer only. Do not mention internal roles, review steps, or the orchestration process."
        )
        final_message = await _run_agent_turn(planner, final_prompt)
        transcript.append(_transcript_message("planner", final_message))

        return {
            "stop_reason": "pipeline_complete",
            "message_count": len(transcript),
            "final_message": final_message,
            "transcript": transcript,
        }
    finally:
        for client in clients:
            await client.close()
