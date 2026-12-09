"""The fix-PR gate (docs/FIX_PROTOCOL.md): a finished report either yields no PR, with the first failing reason, or a
fix plan limited to the culprit release's files. Pure: no model call, no I/O."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from incident_investigator.domain.evidence import Evidence
from incident_investigator.domain.report import Report

REPO_CAUSES = frozenset({"config_change", "bad_deploy", "code_defect", "schema_change"})
CONFIG_SUFFIXES = (".env", ".yaml", ".yml", ".json", ".toml", ".ini", ".properties")
COMPARE, DEPLOYS = "github-compare", "github-deployments"


@dataclass(frozen=True)
class NoFix:
    step: int
    reason: str


@dataclass(frozen=True)
class FixPlan:
    tier: int                     # 1 revert, 2 config hunk, 3 model-written fix
    service: str
    base: str
    head: str
    evidence_id: str              # the compare_versions evidence the plan comes from
    files: list[str]              # the only files the fix may touch
    patch: dict[str, str] = field(default_factory=dict)   # file -> inverse patch (tiers 1 and 2)
    why: str = ""


def invert_patch(patch: str) -> str:
    """The inverse of a unified-diff hunk: removed lines come back, added lines go, hunk headers swap sides. Within a
    run of changed lines the removals come first, as diff tools write them."""
    out: list[str] = []
    minus: list[str] = []
    plus: list[str] = []

    def flush() -> None:
        out.extend(minus + plus)
        minus.clear()
        plus.clear()

    for line in patch.splitlines():
        if line.startswith("-"):
            plus.append("+" + line[1:])
        elif line.startswith("+"):
            minus.append("-" + line[1:])
        else:
            flush()
            m = re.match(r"@@ -(\S+) \+(\S+) @@(.*)", line) if line.startswith("@@") else None
            out.append(f"@@ -{m.group(2)} +{m.group(1)} @@{m.group(3)}" if m else line)
    flush()
    return "\n".join(out)


def _ev(e: Evidence | Mapping[str, Any]) -> Evidence:
    return e if isinstance(e, Evidence) else Evidence.model_validate(e)


def _commits(e: Evidence) -> int | None:
    m = re.search(r":\s*(\d+) commits?,", e.summary.splitlines()[0] if e.summary else "")
    return int(m.group(1)) if m else None


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def plan_fix(report: Report, evidence: Mapping[str, Evidence | Mapping[str, Any]], impact_started_at: datetime, *,
             critic_verdict: str | None) -> FixPlan | NoFix:
    """`critic_verdict` is the independent critic's last decision, None when the system has no critic. The report's
    `critic_approved` check is not enough: a system without a critic sets it from its own judgement."""
    if report.verdict.value != "conclusive" or report.root_cause is None:
        return NoFix(1, "the verdict is not conclusive")
    if critic_verdict != "approve" or not report.termination_checks.get("critic_approved"):
        return NoFix(2, "no independent critic approved the cause")
    service, category = report.root_cause.service, report.root_cause.category.value
    if category not in REPO_CAUSES:
        return NoFix(3, f"{category} is not fixed by a change to a repository")

    items = [_ev(e) for e in evidence.values()]
    diffs = [e for e in items if e.connector == COMPARE and e.query.get("service") == service and e.records]
    ranges = {(e.query.get("base"), e.query.get("head")): e for e in diffs}
    if not ranges:
        return NoFix(4, f"no diff of {service} was fetched in this run")
    if len(ranges) > 1:
        cited = {i for f in report.facts for i in f.evidence_ids}
        ranges = {k: e for k, e in ranges.items() if e.id in cited}
        if len(ranges) != 1:
            return NoFix(5, f"diffs of {len(diffs)} releases of {service} were fetched and the report does not cite "
                            f"exactly one")
    (base, head), culprit = next(iter(ranges.items()))

    deploys = [r for e in items if e.connector == DEPLOYS and e.query.get("service") == service
               for r in e.records if isinstance(r, dict) and r.get("ref") and r.get("created_at")]
    before = [r for r in deploys if _dt(r["created_at"]) <= impact_started_at]
    if before:
        live = max(before, key=lambda r: _dt(r["created_at"]))["ref"]
        if live != head:
            return NoFix(6, f"the cited release {head} is not the last one before impact ({live})")

    files = [r["filename"] for r in culprit.records]
    plan = dict(service=service, base=str(base), head=str(head), evidence_id=culprit.id, files=files)
    if any("migration" in f.lower() for f in files):
        return FixPlan(3, **plan, why="a schema change is undone by a new forward migration")
    if not all(r.get("status") == "modified" and r.get("patch") for r in culprit.records):
        # An added, removed or renamed file, or a diff GitHub sent without a patch (binary or too large), does not
        # invert into a correct revert.
        return FixPlan(3, **plan, why="the release adds, removes or renames files, or a file's patch is missing")
    if _commits(culprit) == 1:
        return FixPlan(1, **plan, patch={r["filename"]: invert_patch(r.get("patch", "")) for r in culprit.records},
                       why=f"{head} is a single commit")
    config = [r for r in culprit.records if r["filename"].lower().endswith(CONFIG_SUFFIXES)]
    if config:
        return FixPlan(2, **{**plan, "files": [r["filename"] for r in config]},
                       patch={r["filename"]: invert_patch(r.get("patch", "")) for r in config},
                       why=f"only the config files of {head}; its other commits stay")
    return FixPlan(3, **plan, why=f"{head} has several commits and no config file to undo")
