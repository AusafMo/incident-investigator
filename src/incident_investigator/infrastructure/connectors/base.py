"""Shared connector machinery: HTTP with retries (tenacity), a circuit breaker per source (purgatory),
a per-incident result cache, and the conversion of every outcome into a `ToolResult`.

Connectors never raise to agents. Failures come back as ERROR results with a typed `error_kind`, so a
broken source degrades the investigation instead of crashing it.
"""

import json
from contextvars import ContextVar
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from purgatory import AsyncCircuitBreakerFactory
from purgatory.domain.model import OpenedState
from tenacity import AsyncRetrying, RetryCallState, retry_if_exception_type, stop_after_attempt, wait_exponential

from incident_investigator.domain.evidence import (
    Completeness,
    ErrorKind,
    Evidence,
    SourceKind,
    ToolResult,
    ToolStatus,
)

EventHook = Callable[[str, dict[str, Any]], Awaitable[None]]

# Attempts used by the current tool call. A context variable, so parallel calls don't share it.
_attempts: ContextVar[int] = ContextVar("attempts", default=1)


async def _no_events(_type: str, _payload: dict[str, Any]) -> None:
    return None


class TransientError(Exception):
    """Worth retrying: timeouts, rate limits, 5xx."""

    def __init__(self, kind: ErrorKind, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind


class PermanentError(Exception):
    """Not worth retrying: bad request, not found."""

    def __init__(self, kind: ErrorKind, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind


class Connector:
    name: str = "connector"
    # Position in the connector hierarchy, e.g. "observability/metrics". Agents choose by category.
    category: str = ""
    kind: SourceKind = SourceKind.METRICS
    tags: tuple[str, ...] = ()

    def __init__(self, http: httpx.AsyncClient | None, breakers: AsyncCircuitBreakerFactory, *,
                 attempts: int = 3, on_event: EventHook = _no_events) -> None:
        self.http = http
        self.breakers = breakers
        self.attempts = attempts
        self.on_event = on_event
        self.cache: dict[str, ToolResult] = {}
        # Live sources only (set by the live data plane): the wall clock and the ingestion delay used by settle().
        self.clock: Callable[[], datetime] | None = None
        self.ingest_delay = 60.0

    def settle(self, *times: str) -> tuple[str, ...]:
        """Window bounds clamped to the settled past: no later than now minus the ingestion delay, in whole seconds.

        Called before a windowed call is recorded, so its tool_result event carries the resolved bounds. Running the
        same args again (the critic's evidence re-check) then asks for a window that is already complete, gets the
        same samples and lines, and so the same content-hashed evidence id. Without a clock (simulated worlds) the
        bounds pass through unchanged. Unparseable values also pass through; the query reports them."""
        if self.clock is None:
            return times
        limit = (self.clock().astimezone(UTC) - timedelta(seconds=self.ingest_delay)).replace(microsecond=0)
        out = []
        for value in times:
            try:
                ts = datetime.fromisoformat(value)
            except (TypeError, ValueError):
                out.append(value)
                continue
            ts = ts if ts.tzinfo else ts.replace(tzinfo=UTC)
            out.append(iso(limit) if ts > limit else value)
        return tuple(out)

    # --- HTTP ---------------------------------------------------------------------------------
    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self.http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise TransientError(ErrorKind.TIMEOUT, f"{self.name} timed out") from exc
        except httpx.TransportError as exc:
            raise TransientError(ErrorKind.UNAVAILABLE, f"{self.name} unreachable: {exc}") from exc
        if response.status_code == 429:
            raise TransientError(ErrorKind.RATE_LIMITED, f"{self.name} rate limited the request")
        if response.status_code == 504:
            raise TransientError(ErrorKind.TIMEOUT, f"{self.name} gateway timeout")
        if response.status_code >= 500:
            raise TransientError(ErrorKind.UNAVAILABLE, f"{self.name} returned {response.status_code}")
        if response.status_code >= 400:
            raise PermanentError(ErrorKind.INVALID_REQUEST, f"{self.name} rejected the request: {response.text[:300]}")
        return response

    async def _with_resilience(self, tool: str, method: str, path: str, **kwargs: Any) -> tuple[httpx.Response, int]:
        return await self.resilient(tool, lambda: self._request(method, path, **kwargs))

    async def resilient(self, tool: str, call: Callable[[], Awaitable[Any]]) -> tuple[Any, int]:
        """Run one upstream call with retries on transient errors, behind this source's circuit breaker.
        `call` raises `TransientError` or `PermanentError`; any transport (HTTP, MCP) fits."""
        attempts = 0

        async def before_sleep(state: RetryCallState) -> None:
            exc = state.outcome.exception() if state.outcome else None
            await self.on_event("tool_retry", {"tool": tool, "attempt": state.attempt_number,
                                               "error_kind": str(getattr(exc, "kind", "")), "error": str(exc)})

        retrying = AsyncRetrying(
            stop=stop_after_attempt(self.attempts),
            wait=wait_exponential(multiplier=0.05, max=0.4),
            retry=retry_if_exception_type(TransientError),
            before_sleep=before_sleep,
            reraise=True,
        )
        async for attempt in retrying:
            with attempt:
                attempts = attempt.retry_state.attempt_number
                _attempts.set(attempts)
                async with await self.breakers.get_breaker(self.kind.value):
                    response = await call()
        return response, attempts

    async def get_json(self, tool: str, path: str, params: dict[str, Any] | None = None) -> tuple[Any, int]:
        response, attempts = await self._with_resilience(tool, "GET", path, params=params)
        _attempts.set(max(_attempts.get(), attempts))
        return response.json(), attempts

    # --- Tool envelope --------------------------------------------------------------------------
    async def run(self, tool: str, args: dict[str, Any], fetch: Callable[[], Awaitable[Evidence | None]]) -> ToolResult:
        """Run one tool call: cache lookup, resilient fetch, and a ToolResult whatever happens."""
        key = json.dumps({"tool": tool, "args": args}, sort_keys=True, default=str)
        if key in self.cache:
            cached = self.cache[key].model_copy(update={"cached": True})
            await self.on_event("tool_result", self._event_payload(cached, args))
            return cached

        await self.on_event("tool_called", {"tool": tool, "connector": self.name, "category": self.category,
                                            "args": args})
        _attempts.set(1)
        try:
            evidence = await fetch()
        except OpenedState:
            await self.on_event("circuit_opened", {"tool": tool, "source": self.kind.value})
            result = ToolResult(tool=tool, status=ToolStatus.ERROR, error_kind=ErrorKind.CIRCUIT_OPEN,
                                error=f"{self.name} circuit is open after repeated failures; try later or "
                                      f"use another source.")
        except (TransientError, PermanentError) as exc:
            result = ToolResult(tool=tool, status=ToolStatus.ERROR, error_kind=exc.kind, error=str(exc),
                                attempts=_attempts.get())
        else:
            if evidence is None:
                result = ToolResult(tool=tool, status=ToolStatus.NO_DATA, attempts=_attempts.get(),
                                    error="no matching data in the requested window")
            else:
                status = ToolStatus.PARTIAL if evidence.completeness == Completeness.PARTIAL else ToolStatus.OK
                result = ToolResult(tool=tool, status=status, evidence=evidence, attempts=_attempts.get())
            self.cache[key] = result
        await self.on_event("tool_result", self._event_payload(result, args))
        return result

    def _event_payload(self, result: ToolResult, args: dict[str, Any]) -> dict[str, Any]:
        ev = result.evidence
        return {"tool": result.tool, "connector": self.name, "args": args, "status": str(result.status),
                "evidence_id": ev.id if ev else None, "completeness": str(ev.completeness) if ev else None,
                "summary": ev.summary if ev else result.error, "error_kind": str(result.error_kind or ""),
                "attempts": result.attempts, "cached": result.cached}

    def evidence(self, *, query: dict[str, Any], summary: str, records: list[Any],
                 completeness: Completeness = Completeness.COMPLETE) -> Evidence:
        return Evidence.build(kind=self.kind, source=self.category, connector=self.name, query=query,
                              summary=summary, records=records, completeness=completeness)


def hhmm(ts, *, with_date: bool = False) -> str:
    """Compact UTC time for summaries shown to the model. Include the date whenever a window spans days."""
    return ts.strftime("%Y-%m-%d %H:%M") if with_date else ts.strftime("%H:%M")


def spans_days(first, last) -> bool:
    return (last - first).total_seconds() > 20 * 3600 or first.date() != last.date()


def iso(ts) -> str:
    return ts.isoformat().replace("+00:00", "Z")
