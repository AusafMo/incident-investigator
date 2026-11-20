"""A scenario world: everything that 'happened', which the synthetic upstreams filter per query.

Layout of `data/scenarios/<id>/`:
    incident.json                the incident as reported
    world/context.json           topology, owners, SLOs, baselines, runbooks
    world/metrics.jsonl          one series per line
    world/logs.jsonl             one log line per line
    world/spans.jsonl            one span per line
    world/deployments.jsonl      deployments with their status history
    world/comparisons.jsonl      code/config diffs between refs
    world/flags.jsonl            feature-flag changes
    world/tickets.jsonl          tickets and customer reports
    world/incidents.jsonl        past incidents
    world/faults.json            fault-injection rules for the upstreams
Ground truth is never stored here.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from incident_investigator.domain.incident import Incident


class Series(BaseModel):
    metric: str
    labels: dict[str, str]
    points: list[tuple[datetime, float]]


class LogLine(BaseModel):
    ts: datetime
    service: str
    level: str
    message: str
    labels: dict[str, str] = Field(default_factory=dict)


class Span(BaseModel):
    trace_id: str
    span_id: str
    ts: datetime
    service: str
    operation: str
    duration_ms: float
    status: Literal["ok", "error"]
    attributes: dict[str, str] = Field(default_factory=dict)


class DeploymentStatus(BaseModel):
    state: Literal["queued", "in_progress", "success", "failure", "inactive"]
    at: datetime
    description: str = ""


class Deployment(BaseModel):
    id: int
    service: str
    ref: str
    sha: str
    environment: str = "production"
    created_at: datetime
    creator: str = "ci-bot"
    description: str = ""
    statuses: list[DeploymentStatus] = Field(default_factory=list)


class ChangedFile(BaseModel):
    filename: str
    status: Literal["added", "modified", "removed"] = "modified"
    patch: str


class Comparison(BaseModel):
    service: str
    base: str
    head: str
    files: list[ChangedFile]
    commits: list[dict[str, str]] = Field(default_factory=list)


class FlagChange(BaseModel):
    flag: str
    service: str
    at: datetime
    action: Literal["created", "enabled", "rollout", "disabled"]
    rollout_percent: int | None = None
    actor: str = "release-bot"
    note: str = ""


class Ticket(BaseModel):
    id: str
    title: str
    body: str
    created_at: datetime
    labels: list[str] = Field(default_factory=list)
    reporter: str = "support"


class PastIncident(BaseModel):
    id: str
    title: str
    date: datetime
    services: list[str]
    summary: str
    root_cause: str


class ServiceInfo(BaseModel):
    name: str
    owner: str
    tier: int = 2
    repo: str
    depends_on: list[str] = Field(default_factory=list)


class Context(BaseModel):
    services: list[ServiceInfo]
    slos: dict[str, str] = Field(default_factory=dict)
    # service -> metric -> normal value
    baselines: dict[str, dict[str, float]] = Field(default_factory=dict)
    runbooks: dict[str, str] = Field(default_factory=dict)


class ObjectVersion(BaseModel):
    """One observed version of a Kubernetes object (a summarised spec), for describe and diff tools."""
    kind: str
    name: str
    at: datetime
    spec: dict[str, Any]


FaultSource = Literal["metrics", "logs", "traces", "deploys", "compare", "flags", "tickets", "incidents", "context",
                      "kubernetes"]


class FaultRule(BaseModel):
    source: FaultSource
    kind: Literal["timeout", "rate_limited", "server_error", "partial", "no_data"]
    # Apply to the first `times` matching requests; None means every request.
    times: int | None = None
    # Substring matches against the request's query string; empty matches everything.
    match: dict[str, str] = Field(default_factory=dict)
    # For partial results: the share of records kept.
    coverage: float = 0.6


class World(BaseModel):
    incident: Incident
    context: Context
    series: list[Series] = Field(default_factory=list)
    logs: list[LogLine] = Field(default_factory=list)
    spans: list[Span] = Field(default_factory=list)
    deployments: list[Deployment] = Field(default_factory=list)
    comparisons: list[Comparison] = Field(default_factory=list)
    flags: list[FlagChange] = Field(default_factory=list)
    tickets: list[Ticket] = Field(default_factory=list)
    incidents: list[PastIncident] = Field(default_factory=list)
    objects: list[ObjectVersion] = Field(default_factory=list)
    faults: list[FaultRule] = Field(default_factory=list)

    @classmethod
    def load(cls, scenario_dir: Path) -> "World":
        if "ground_truth" in scenario_dir.resolve().parts:
            raise PermissionError("the world loader never reads ground truth")
        w = scenario_dir / "world"

        def jsonl(name: str) -> list[dict]:
            path = w / name
            if not path.exists():
                return []
            return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

        faults = json.loads((w / "faults.json").read_text()) if (w / "faults.json").exists() else []
        return cls(
            incident=Incident.model_validate_json((scenario_dir / "incident.json").read_text()),
            context=Context.model_validate_json((w / "context.json").read_text()),
            series=jsonl("metrics.jsonl"),
            logs=jsonl("logs.jsonl"),
            spans=jsonl("spans.jsonl"),
            deployments=jsonl("deployments.jsonl"),
            comparisons=jsonl("comparisons.jsonl"),
            flags=jsonl("flags.jsonl"),
            tickets=jsonl("tickets.jsonl"),
            incidents=jsonl("incidents.jsonl"),
            objects=jsonl("objects.jsonl"),
            faults=faults,
        )

    def service(self, name: str) -> ServiceInfo | None:
        return next((s for s in self.context.services if s.name == name), None)
