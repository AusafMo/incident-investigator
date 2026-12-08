"""Builds the chat client every agent uses."""

from collections.abc import Sequence
from typing import Any

from agent_framework.openai import OpenAIChatCompletionClient

from incident_investigator.config import Settings
from incident_investigator.infrastructure.llm.dsml import DsmlRepair
from incident_investigator.infrastructure.llm.replay import RecordReplayMiddleware


class LlmConfigError(RuntimeError):
    """The LLM is not configured for the requested mode."""


def function_invocation_config(*, max_function_calls: int = 12, max_seconds: float = 120.0) -> dict[str, Any]:
    """Agent-level caps. Detailed errors are required so the evidence gate's reasons reach the model."""
    return {
        "include_detailed_errors": True,
        "max_function_calls": max_function_calls,
        "max_duration_seconds": max_seconds,
        "max_consecutive_errors_per_request": 3,
        # Run a turn's tool calls in the order the model issued them, so state writes (and hypothesis ids)
        # never depend on timing and recorded runs replay exactly.
        "allow_concurrent_invocation": False,
    }


def build_chat_client(
    settings: Settings,
    *,
    extra_middleware: Sequence[Any] = (),
    max_function_calls: int = 12,
    max_seconds: float = 120.0,
) -> tuple[OpenAIChatCompletionClient, RecordReplayMiddleware]:
    key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
    if key is None and settings.llm_mode != "replay":
        raise LlmConfigError("LLM_API_KEY is not set. Add it to .env, or run with LLM_MODE=replay.")
    if not settings.llm_model and settings.llm_mode != "replay":
        raise LlmConfigError("LLM_MODEL is not set. Add the model id for your endpoint to .env.")
    # Replay keys include the model id, so a cache only replays under the model it was recorded with.
    model = settings.llm_model or "unset"

    replay = RecordReplayMiddleware(settings.llm_cache_dir, settings.llm_mode, model)
    client = OpenAIChatCompletionClient(
        model,
        api_key=key or "replay-only",
        base_url=settings.llm_base_url,
        middleware=[replay, DsmlRepair(), *extra_middleware],
        function_invocation_configuration=function_invocation_config(
            max_function_calls=max_function_calls, max_seconds=max_seconds
        ),
    )
    return client, replay


def request_options(settings: Settings) -> dict[str, Any]:
    """Per-request options every agent sends. MAF passes unknown keys through to the OpenAI client."""
    body: dict[str, Any] = {}
    if settings.llm_thinking is not None:
        body["thinking"] = {"type": settings.llm_thinking}
    if settings.llm_reasoning_effort is not None:
        body["reasoning_effort"] = settings.llm_reasoning_effort
    return {"extra_body": body} if body else {}
