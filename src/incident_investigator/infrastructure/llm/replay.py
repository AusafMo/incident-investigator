"""Record and replay LLM responses through MAF chat middleware.

Requests are keyed on a canonical form of the model, messages, tools and the options that affect
the answer. Volatile fields (message ids, raw provider payloads) are excluded, so a replayed run
issues byte-identical keys as long as prompts and tool results are deterministic.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from agent_framework import ChatContext, ChatMiddleware, ChatResponse, Message

from incident_investigator.config import LlmMode

# Options that change what the model returns. Everything else is transport detail.
_KEYED_OPTIONS = ("model", "temperature", "top_p", "max_tokens", "tool_choice", "response_format", "seed",
                  "extra_body")


class ReplayMissError(RuntimeError):
    """Replay mode found no recorded response for a request."""


def _canonical_content(content: Any) -> dict[str, Any]:
    data = content.to_dict(exclude={"raw_representation", "additional_properties", "annotations"})
    data.pop("id", None)
    return data


def _canonical_message(message: Message) -> dict[str, Any]:
    return {"role": str(message.role), "contents": [_canonical_content(c) for c in message.contents]}


def _canonical_tool(tool: Any) -> dict[str, Any]:
    name = getattr(tool, "name", None)
    if name is None and isinstance(tool, Mapping):
        return dict(tool)
    params = tool.parameters() if callable(getattr(tool, "parameters", None)) else None
    return {"name": name, "parameters": params}


def request_key(model: str, messages: Sequence[Message], options: Mapping[str, Any] | None) -> str:
    options = options or {}
    canonical = {
        "model": model,
        "messages": [_canonical_message(m) for m in messages],
        "tools": [_canonical_tool(t) for t in options.get("tools") or []],
        "options": {k: options[k] for k in _KEYED_OPTIONS if options.get(k) is not None},
    }
    blob = json.dumps(canonical, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


class RecordReplayMiddleware(ChatMiddleware):
    def __init__(self, store_dir: Path, mode: LlmMode, model: str) -> None:
        self.store_dir = store_dir
        self.mode = mode
        self.model = model
        self.hits = 0
        self.recorded = 0
        if mode != "live":
            store_dir.mkdir(parents=True, exist_ok=True)

    async def process(self, context: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
        if self.mode == "live":
            await call_next()
            return
        if context.stream:
            raise NotImplementedError("record/replay supports non-streaming calls only")

        key = request_key(self.model, context.messages, context.options)
        path = self.store_dir / f"{key}.json"

        if self.mode == "replay":
            if not path.exists():
                raise ReplayMissError(f"no recorded response for request {key[:12]}")
            context.result = ChatResponse.from_dict(json.loads(path.read_text()))
            self.hits += 1
            return

        await call_next()
        if isinstance(context.result, ChatResponse):
            path.write_text(json.dumps(context.result.to_dict(exclude={"raw_representation"}), default=str))
            self.recorded += 1
