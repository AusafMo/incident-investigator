"""Record and replay LLM responses through MAF chat middleware.

Requests are keyed on a canonical form of the model, messages, tools and the options that affect
the answer. Volatile fields (message ids, raw provider payloads) are excluded, so a replayed run
issues byte-identical keys as long as prompts and tool results are deterministic.
"""

import hashlib
import itertools
import json
import os
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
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


def _canonical(model: str, messages: Sequence[Message], options: Mapping[str, Any] | None) -> dict[str, Any]:
    options = options or {}
    return {
        "model": model,
        "messages": [_canonical_message(m) for m in messages],
        "tools": [_canonical_tool(t) for t in options.get("tools") or []],
        "options": {k: options[k] for k in _KEYED_OPTIONS if options.get(k) is not None},
    }


def _key(canonical: dict[str, Any]) -> str:
    blob = json.dumps(canonical, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def request_key(model: str, messages: Sequence[Message], options: Mapping[str, Any] | None) -> str:
    return _key(_canonical(model, messages, options))


def candidate_keys(model: str, messages: Sequence[Message], options: Mapping[str, Any] | None,
                   limit: int = 720) -> Iterator[str]:
    """The exact key first, then the same request with the trailing tool results in other orders.

    The framework runs a turn's tool calls concurrently and appends results as they finish, so a recorded
    request can hold the same results in a different order. Replay accepts any ordering of that last block.
    """
    canonical = _canonical(model, messages, options)
    yield _key(canonical)
    msgs = canonical["messages"]
    start = len(msgs)
    while start > 0 and msgs[start - 1]["contents"] and all(
            c.get("type") == "function_result" for c in msgs[start - 1]["contents"]):
        start -= 1
    tail = msgs[start:]
    if len(tail) > 1:
        units, rebuild = tail, lambda perm: msgs[:start] + list(perm)
    elif len(tail) == 1 and len(tail[0]["contents"]) > 1:
        units, rebuild = tail[0]["contents"], lambda perm: msgs[:start] + [{**tail[0], "contents": list(perm)}]
    else:
        return
    for perm in itertools.islice(itertools.permutations(units), 1, limit):
        yield _key({**canonical, "messages": rebuild(perm)})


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
            found = next((p for k in candidate_keys(self.model, context.messages, context.options)
                          if (p := self.store_dir / f"{k}.json").exists()), None)
            if found is None:
                if dump := os.environ.get("REPLAY_DEBUG_DIR"):
                    Path(dump).mkdir(parents=True, exist_ok=True)
                    (Path(dump) / f"miss-{key[:12]}.json").write_text(json.dumps(
                        _canonical(self.model, context.messages, context.options), indent=1, default=str))
                raise ReplayMissError(f"no recorded response for request {key[:12]}")
            context.result = ChatResponse.from_dict(json.loads(found.read_text()))
            self.hits += 1
            return

        await call_next()
        if dump := os.environ.get("REPLAY_DEBUG_DIR"):  # the recorded side of a replay miss, for diffing
            Path(dump).mkdir(parents=True, exist_ok=True)
            (Path(dump) / f"rec-{key[:12]}.json").write_text(json.dumps(
                _canonical(self.model, context.messages, context.options), indent=1, default=str))
        if isinstance(context.result, ChatResponse):
            path.write_text(json.dumps(context.result.to_dict(exclude={"raw_representation"}), default=str))
            self.recorded += 1
