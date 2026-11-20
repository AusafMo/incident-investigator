"""A scripted chat client for offline tests.

Built on MAF's documented extension point (`BaseChatClient._inner_get_response`) and composed with
the same layers as the real OpenAI client, so tool calling, middleware and telemetry behave the same.
"""

import itertools
import json
from collections.abc import Callable, Sequence
from typing import Any

from agent_framework import BaseChatClient, ChatMiddlewareLayer, ChatResponse, Content, Message
from agent_framework._tools import FunctionInvocationLayer
from agent_framework.observability import ChatTelemetryLayer

# A responder sees the conversation so far and returns the assistant's next contents.
Responder = Callable[[Sequence[Message]], list[Content]]

_call_ids = itertools.count(1)


def say(text: str) -> list[Content]:
    return [Content.from_text(text)]


def call(name: str, **arguments: Any) -> list[Content]:
    return [Content.from_function_call(f"call-{next(_call_ids)}", name, arguments=json.dumps(arguments))]


def last_tool_result(messages: Sequence[Message]) -> str | None:
    """The text of the most recent tool result, or None if the last turn was not a tool result."""
    for content in messages[-1].contents:
        if content.type == "function_result":
            return str(content.result if content.result is not None else content.exception)
    return None


class ScriptedChatClient(FunctionInvocationLayer, ChatMiddlewareLayer, ChatTelemetryLayer, BaseChatClient):
    OTEL_PROVIDER_NAME = "scripted"

    def __init__(self, responder: Responder | Sequence[list[Content]], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        if callable(responder):
            self._responder = responder
        else:
            turns = iter(list(responder))
            self._responder = lambda _messages: next(turns)
        self.requests: list[list[Message]] = []

    async def _inner_get_response(self, *, messages, stream, options, **kwargs):  # type: ignore[override]
        if stream:
            raise NotImplementedError("scripted client is non-streaming")
        self.requests.append(list(messages))
        contents = self._responder(messages)
        return ChatResponse(
            messages=[Message(role="assistant", contents=contents)],
            usage_details={"input_token_count": 10, "output_token_count": 5, "total_token_count": 15},
        )
