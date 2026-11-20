"""Evidence returned by tools, and the result envelope every tool call produces.

Evidence ids are derived from content (source, query, records), not from arrival order, so parallel
calls and replays always produce the same ids.
"""

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, computed_field


class ToolStatus(StrEnum):
    OK = "OK"
    PARTIAL = "PARTIAL"
    NO_DATA = "NO_DATA"
    ERROR = "ERROR"


class ErrorKind(StrEnum):
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    CIRCUIT_OPEN = "circuit_open"
    INVALID_REQUEST = "invalid_request"
    BUDGET_EXHAUSTED = "budget_exhausted"


class Completeness(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


class SourceKind(StrEnum):
    """What kind of source produced the evidence. Sets the evidence id prefix and its reliability."""

    ALERT = "alert"
    METRICS = "metrics"
    LOGS = "logs"
    TRACES = "traces"
    DEPLOYS = "deploys"
    CONFIG = "config"
    FLAGS = "flags"
    TICKETS = "tickets"
    HISTORY = "history"
    CONTEXT = "context"
    WEB = "web"


# Fixed before any eval run. Change-management records are the most trustworthy, tickets and the
# web the least.
RELIABILITY: dict[SourceKind, float] = {
    SourceKind.ALERT: 0.9,
    SourceKind.DEPLOYS: 0.95,
    SourceKind.CONFIG: 0.95,
    SourceKind.FLAGS: 0.95,
    SourceKind.METRICS: 0.9,
    SourceKind.TRACES: 0.9,
    SourceKind.CONTEXT: 0.9,
    SourceKind.LOGS: 0.85,
    SourceKind.TICKETS: 0.5,
    SourceKind.HISTORY: 0.4,
    SourceKind.WEB: 0.35,
}

_PREFIX: dict[SourceKind, str] = {
    SourceKind.ALERT: "alert", SourceKind.METRICS: "met", SourceKind.LOGS: "log", SourceKind.TRACES: "trc",
    SourceKind.DEPLOYS: "dep", SourceKind.CONFIG: "cfg", SourceKind.FLAGS: "flg", SourceKind.TICKETS: "tkt",
    SourceKind.HISTORY: "inc", SourceKind.CONTEXT: "ctx", SourceKind.WEB: "web",
}


def evidence_id(kind: SourceKind, query: dict[str, Any], records: list[Any]) -> str:
    blob = json.dumps({"q": query, "r": records}, sort_keys=True, default=str, separators=(",", ":"))
    return f"ev:{_PREFIX[kind]}-{hashlib.sha256(blob.encode()).hexdigest()[:8]}"


class Evidence(BaseModel):
    id: str
    kind: SourceKind
    # Category path in the connector hierarchy, e.g. "observability/metrics".
    source: str
    connector: str
    query: dict[str, Any]
    summary: str
    records: list[Any] = Field(default_factory=list)
    completeness: Completeness = Completeness.COMPLETE
    window_start: datetime | None = None
    window_end: datetime | None = None

    @computed_field
    @property
    def reliability(self) -> float:
        return RELIABILITY[self.kind]

    @classmethod
    def build(cls, *, kind: SourceKind, source: str, connector: str, query: dict[str, Any], summary: str,
              records: list[Any], completeness: Completeness = Completeness.COMPLETE, **extra: Any) -> "Evidence":
        return cls(id=evidence_id(kind, query, records), kind=kind, source=source, connector=connector,
                   query=query, summary=summary, records=records, completeness=completeness, **extra)


class ToolResult(BaseModel):
    """What every data tool returns to an agent."""

    tool: str
    status: ToolStatus
    evidence: Evidence | None = None
    error_kind: ErrorKind | None = None
    error: str | None = None
    attempts: int = 1
    cached: bool = False

    def for_model(self) -> str:
        """Compact text for the model: status, evidence id, completeness and the summary."""
        if self.evidence is None:
            return f"[{self.status}] {self.tool}: {self.error or 'no data'}"
        ev = self.evidence
        head = f"[{self.status}] {ev.id} ({ev.source}, completeness={ev.completeness})"
        return f"{head}\n{ev.summary}"
