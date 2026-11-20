"""Authoring kit for scenario worlds.

A scenario script describes what "happened" with these builders and writes two things:
    data/scenarios/<id>/          the world the system investigates (no answers in it)
    data/ground_truth/<id>.json   the answer sheet, read only by the grader
Times are minutes relative to the scenario's reference time T0.
"""

import hashlib
import json
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2] / "data"


class Scenario:
    def __init__(self, sid: str, t0: datetime) -> None:
        self.sid = sid
        self.t0 = t0.astimezone(UTC)
        self.incident: dict[str, Any] = {}
        self.context: dict[str, Any] = {"services": [], "slos": {}, "baselines": {}, "runbooks": {}}
        self.rows: dict[str, list[dict]] = {k: [] for k in ("metrics", "logs", "spans", "deployments", "comparisons",
                                                             "flags", "tickets", "incidents")}
        self.faults: list[dict] = []
        self.truth: dict[str, Any] = {}

    def t(self, minute: float) -> str:
        return (self.t0 + timedelta(minutes=minute)).isoformat().replace("+00:00", "Z")

    # --- incident and context --------------------------------------------------------------------
    def set_incident(self, *, id: str, title: str, description: str, severity: str, impact_minute: float,
                     declared_minute: float, services: list[str], alerts: Iterable[dict] = (),
                     reports: Iterable[str] = (), error_signature: str | None = None) -> None:
        self.incident = {
            "id": id, "title": title, "description": description, "severity": severity,
            "impact_started_at": self.t(impact_minute), "declared_at": self.t(declared_minute),
            "affected_services": services, "reports": list(reports), "error_signature": error_signature,
            "alerts": [{"name": a["name"], "service": a["service"], "summary": a["summary"],
                        "fired_at": self.t(a["minute"]),
                        "resolved_at": self.t(a["resolved_minute"]) if a.get("resolved_minute") is not None else None}
                       for a in alerts],
        }

    def service(self, name: str, *, owner: str, tier: int = 2, depends_on: Iterable[str] = (),
                baselines: dict[str, float] | None = None, slo: str | None = None, runbook: str | None = None) -> None:
        self.context["services"].append({"name": name, "owner": owner, "tier": tier, "repo": f"example/{name}",
                                         "depends_on": list(depends_on)})
        if baselines:
            self.context["baselines"][name] = baselines
        if slo:
            self.context["slos"][name] = slo
        if runbook:
            self.context["runbooks"][name] = runbook

    # --- telemetry -------------------------------------------------------------------------------
    def series(self, service: str, metric: str, value: Callable[[float], float], *, start: float = -90,
               end: float = 45, step: float = 1, labels: dict[str, str] | None = None) -> None:
        points, m = [], start
        while m <= end:
            points.append([self.t(m), round(float(value(m)), 4)])
            m += step
        self.rows["metrics"].append({"metric": metric, "labels": {"service": service, **(labels or {})}, "points": points})

    def log(self, service: str, level: str, message: str, minutes: Iterable[float], **labels: str) -> None:
        for m in minutes:
            self.rows["logs"].append({"ts": self.t(m), "service": service, "level": level, "message": message,
                                      "labels": labels})

    def logs_numbered(self, service: str, level: str, template: str, minutes: Iterable[float], start: int = 1000) -> None:
        for i, m in enumerate(minutes):
            self.log(service, level, template.format(n=start + i), [m])

    def span(self, service: str, operation: str, minute: float, duration_ms: float, status: str = "ok",
             count: int = 1, **attributes: str) -> None:
        for i in range(count):
            n = len(self.rows["spans"])
            self.rows["spans"].append({"trace_id": f"tr{n:05d}", "span_id": f"sp{n:05d}", "ts": self.t(minute + i * 0.05),
                                       "service": service, "operation": operation, "duration_ms": duration_ms,
                                       "status": status, "attributes": attributes})

    # --- changes -----------------------------------------------------------------------------------
    def deployment(self, id: int, service: str, ref: str, *, created: float, statuses: list[tuple[str, float]],
                   sha: str | None = None, description: str = "", creator: str = "ci-bot") -> None:
        self.rows["deployments"].append({
            "id": id, "service": service, "ref": ref, "sha": sha or hashlib.sha1(f"{service}@{ref}".encode()).hexdigest()[:12],
            "created_at": self.t(created), "creator": creator, "description": description,
            "statuses": [{"state": s, "at": self.t(m)} for s, m in statuses]})

    def comparison(self, service: str, base: str, head: str, files: list[tuple[str, str]],
                   commits: list[str] = ()) -> None:
        self.rows["comparisons"].append({
            "service": service, "base": base, "head": head,
            "files": [{"filename": f, "status": "modified", "patch": p} for f, p in files],
            "commits": [{"sha": hashlib.sha1(c.encode()).hexdigest()[:7], "message": c, "author": "dev"}
                        for c in commits]})

    def flag(self, flag: str, service: str, minute: float, action: str, percent: int | None = None, note: str = "") -> None:
        self.rows["flags"].append({"flag": flag, "service": service, "at": self.t(minute), "action": action,
                                   "rollout_percent": percent, "note": note})

    def ticket(self, id: str, title: str, body: str, minute: float, labels: Iterable[str] = ()) -> None:
        self.rows["tickets"].append({"id": id, "title": title, "body": body, "created_at": self.t(minute),
                                     "labels": list(labels)})

    def past_incident(self, id: str, title: str, days_ago: int, services: list[str], summary: str, root_cause: str) -> None:
        self.rows["incidents"].append({"id": id, "title": title, "date": self.t(-days_ago * 1440),
                                       "services": services, "summary": summary, "root_cause": root_cause})

    def fault(self, source: str, kind: str, *, times: int | None = None, coverage: float = 0.6, **match: str) -> None:
        self.faults.append({"source": source, "kind": kind, "times": times, "coverage": coverage, "match": match})

    # --- answer sheet ------------------------------------------------------------------------------
    def answer(self, *, verdict: str, service: str | None = None, category: str | None = None,
               accept: Iterable[tuple[str, str]] = (), partial: Iterable[tuple[str, str]] = (),
               chain_keywords: Iterable[str] = (), key_evidence: Iterable[dict] = (),
               distractors: Iterable[str] = (), missing_evidence_keywords: Iterable[str] = (), notes: str = "") -> None:
        self.truth = {
            "scenario": self.sid, "verdict": verdict,
            "root_cause": {"service": service, "category": category} if service else None,
            "accept": [{"service": s, "category": c} for s, c in accept],
            "partial": [{"service": s, "category": c} for s, c in partial],
            "chain_keywords": list(chain_keywords), "key_evidence": list(key_evidence),
            "distractors": list(distractors), "missing_evidence_keywords": list(missing_evidence_keywords),
            "notes": notes,
        }

    def write(self) -> Path:
        out = ROOT / "scenarios" / self.sid
        world = out / "world"
        world.mkdir(parents=True, exist_ok=True)
        (out / "incident.json").write_text(json.dumps(self.incident, indent=2))
        (world / "context.json").write_text(json.dumps(self.context, indent=2))
        names = {"metrics": "metrics.jsonl", "logs": "logs.jsonl", "spans": "spans.jsonl",
                 "deployments": "deployments.jsonl", "comparisons": "comparisons.jsonl", "flags": "flags.jsonl",
                 "tickets": "tickets.jsonl", "incidents": "incidents.jsonl"}
        for key, name in names.items():
            (world / name).write_text("".join(json.dumps(r) + "\n" for r in self.rows[key]))
        (world / "faults.json").write_text(json.dumps(self.faults, indent=2))
        (ROOT / "ground_truth").mkdir(parents=True, exist_ok=True)
        (ROOT / "ground_truth" / f"{self.sid}.json").write_text(json.dumps(self.truth, indent=2))
        return out


def step(at: float, before: float, after: float) -> Callable[[float], float]:
    return lambda m: before if m < at else after


def noisy(base: Callable[[float], float], amplitude: float, seed: int = 7) -> Callable[[float], float]:
    """Deterministic wobble so series don't look flat."""
    return lambda m: max(0.0, base(m) + amplitude * (((int(m * 7919 + seed) % 97) / 97.0) - 0.5))
