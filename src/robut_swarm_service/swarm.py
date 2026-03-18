from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from autogen_agentchat.agents import AssistantAgent
from autogen_agentchat.conditions import TextMentionTermination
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
        handoffs=["specialist", "coder", "reviewer"],
        system_message=(
            "You are the planner. Choose the most suitable agent for each step, keep handoffs intentional, "
            "and only say TERMINATE after the reviewer confirms final quality."
        ),
    )

    specialist = AssistantAgent(
        "specialist",
        model_client=specialist_client,
        handoffs=["planner", "coder", "reviewer"],
        system_message=(
            "You are the specialist. Produce the best direct answer for the user's request, keep it concrete, and "
            "handoff to the reviewer when you have a complete draft."
        ),
    )

    coder = AssistantAgent(
        "coder",
        model_client=coder_client,
        handoffs=["planner", "specialist", "reviewer"],
        system_message=(
            "You are the coder. Implement technical changes, provide commands, patches, and diagnostics with precision, "
            "then handoff for review."
        ),
    )

    reviewer = AssistantAgent(
        "reviewer",
        model_client=reviewer_client,
        handoffs=["planner", "specialist", "coder"],
        system_message=(
            "You are the reviewer. Check the draft for correctness, missing details, and weak assumptions. "
            "If the draft is good enough, handoff to the planner so it can terminate. If not, handoff to the specialist with concrete fixes."
        ),
    )

    termination = TextMentionTermination("TERMINATE")
    clients = [planner_client, specialist_client, coder_client, reviewer_client]
    return Swarm([planner, specialist, coder, reviewer], termination_condition=termination), clients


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


async def run_swarm_task(task: str, settings: Settings) -> dict[str, Any]:
    team, clients = build_swarm(settings)
    try:
        result = await team.run(task=task)
        transcript = [serialize_message(message) for message in result.messages]
        final_message = transcript[-1]["content"] if transcript else None
        return {
            "stop_reason": result.stop_reason,
            "message_count": len(transcript),
            "final_message": final_message,
            "transcript": transcript,
        }
    finally:
        for client in clients:
            await client.close()
