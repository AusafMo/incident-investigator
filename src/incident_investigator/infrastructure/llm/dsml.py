"""Repairs DeepSeek tool calls that leak into message text.

DeepSeek models sometimes emit their native tool-call markup as plain content instead of structured
`tool_calls`, and the provider passes it through unparsed:

    <｜｜DSML｜｜ calls>
    <｜｜DSML｜｜ invoke name="record_fact">
    <｜｜DSML｜｜ parameter name="claim" string="true">Pool pinned at 10</｜｜DSML｜｜ parameter>
    <｜｜DSML｜｜ parameter name="evidence_ids" string="false">["ev:met-1a2b3c4d"]</｜｜DSML｜｜ parameter>
    </｜｜DSML｜｜ invoke>
    </｜｜DSML｜｜ calls>

MAF then sees a final answer and ends the agent's loop. This chat middleware (MAF's official extension
point) converts complete invocations back into function calls, so the normal tool loop runs them.
No official provider or library fix exists for this at the time of writing.
"""

import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from agent_framework import ChatContext, ChatMiddleware, ChatResponse, Content

_BAR = r"[|｜]{1,2}"
_INVOKE = re.compile(rf"<{_BAR}DSML{_BAR}\s*invoke\s+name=\"([^\"]+)\"\s*>(.*?)</{_BAR}DSML{_BAR}\s*invoke\s*>", re.S)
_PARAM = re.compile(rf"<{_BAR}DSML{_BAR}\s*parameter\s+name=\"([^\"]+)\"(?:\s+string=\"(true|false)\")?\s*>(.*?)"
                    rf"</{_BAR}DSML{_BAR}\s*parameter\s*>", re.S)
_BLOCK = re.compile(rf"<{_BAR}DSML{_BAR}\s*(?:calls|function_calls)\s*>.*?(?:</{_BAR}DSML{_BAR}\s*(?:calls|function_calls)\s*>|$)", re.S)
MARKER = "DSML"


def parse_invocations(text: str) -> list[tuple[str, dict[str, Any]]]:
    calls = []
    for name, body in _INVOKE.findall(text):
        args: dict[str, Any] = {}
        for pname, is_string, raw in _PARAM.findall(body):
            raw = raw.strip()
            if is_string == "true":
                args[pname] = raw
            else:
                try:
                    args[pname] = json.loads(raw)
                except json.JSONDecodeError:
                    args[pname] = raw
        calls.append((name, args))
    return calls


class DsmlRepair(ChatMiddleware):
    def __init__(self) -> None:
        self.repaired = 0

    async def process(self, context: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
        await call_next()
        result = context.result
        if not isinstance(result, ChatResponse):
            return
        for message in result.messages:
            new_contents, changed = [], False
            for content in message.contents:
                text = content.text if content.type == "text" else None
                if not text or MARKER not in text:
                    new_contents.append(content)
                    continue
                calls = parse_invocations(text)
                if not calls:
                    new_contents.append(content)
                    continue
                changed = True
                prose = _BLOCK.sub("", text).strip()
                if prose:
                    new_contents.append(Content.from_text(prose))
                for i, (name, args) in enumerate(calls):
                    call_id = "dsml-" + hashlib.sha256(f"{name}{json.dumps(args, sort_keys=True)}{i}".encode()).hexdigest()[:12]
                    new_contents.append(Content.from_function_call(call_id, name, arguments=json.dumps(args)))
            if changed:
                message.contents = new_contents
                self.repaired += 1
