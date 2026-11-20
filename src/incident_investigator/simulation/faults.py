"""Fault injection at the HTTP layer of the synthetic upstreams.

Rules are deterministic: each one applies to the first N matching requests (or all of them), so a
scenario fails the same way on every run. Timeouts are real (the response is held longer than the
client's timeout), so the connector's own timeout and retry code is what handles them.
"""

import asyncio
import json
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from incident_investigator.simulation.world import FaultRule, FaultSource

PARTIAL_HEADER = "x-partial-coverage"


class FaultInjector:
    def __init__(self, rules: list[FaultRule], *, timeout_delay: float) -> None:
        self.rules = rules
        self.timeout_delay = timeout_delay
        self.hits: dict[int, int] = {}
        self.log: list[dict[str, Any]] = []

    def pick(self, source: FaultSource, query: str) -> FaultRule | None:
        for i, rule in enumerate(self.rules):
            if rule.source != source or any(v not in query for v in rule.match.values()):
                continue
            used = self.hits.get(i, 0)
            if rule.times is not None and used >= rule.times:
                continue
            self.hits[i] = used + 1
            self.log.append({"source": source, "kind": rule.kind, "query": query})
            return rule
        return None


class FaultMiddleware:
    """Wraps one upstream app. `source_for` maps a request path to the fault source it belongs to."""

    def __init__(self, app: ASGIApp, injector: FaultInjector, source_for) -> None:
        self.app = app
        self.injector = injector
        self.source_for = source_for

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        source = self.source_for(scope["path"])
        query = scope.get("query_string", b"").decode()
        rule = self.injector.pick(source, f"{scope['path']}?{query}") if source else None
        if rule is None:
            await self.app(scope, receive, send)
            return

        if rule.kind == "timeout":
            await asyncio.sleep(self.injector.timeout_delay)
            await _respond(send, 504, {"error": "upstream timeout"})
        elif rule.kind == "rate_limited":
            await _respond(send, 429, {"error": "rate limited"}, extra=[(b"retry-after", b"0")])
        elif rule.kind == "server_error":
            await _respond(send, 503, {"error": "service unavailable"})
        else:
            # partial / no_data: let the app answer, tell it how much to keep via the scope.
            scope.setdefault("state", {})["fault"] = rule
            await self.app(scope, receive, send)


async def _respond(send: Send, status: int, body: dict, extra: list[tuple[bytes, bytes]] | None = None) -> None:
    payload = json.dumps(body).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]
    await send({"type": "http.response.start", "status": status, "headers": headers + (extra or [])})
    message: Message = {"type": "http.response.body", "body": payload}
    await send(message)


def apply_fault(request_state: Any, records: list) -> tuple[list, float]:
    """Trim records for partial/no_data rules. Returns the kept records and the coverage."""
    rule: FaultRule | None = getattr(request_state, "fault", None)
    if rule is None:
        return records, 1.0
    if rule.kind == "no_data":
        return [], 0.0
    keep = max(0, int(len(records) * rule.coverage))
    return records[:keep], rule.coverage
