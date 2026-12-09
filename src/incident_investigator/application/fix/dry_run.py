"""Dry run of a fix PR (D-56): the gate's decision, and for tiers 1 and 2 the inverse patch, written to the run folder
and the report. Nothing is sent anywhere."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from incident_investigator.application.fix.gate import FixPlan, NoFix, plan_fix
from incident_investigator.domain.report import Report

TIERS = {1: "revert the culprit release", 2: "undo the config change", 3: "a code or migration fix written for review"}


def last_critic_verdict(events: Iterable[Any]) -> str | None:
    def field(e, name):
        value = getattr(e, name) if hasattr(e, name) else e[name]
        return getattr(value, "value", value)
    decisions = [field(e, "payload").get("decision") for e in events if field(e, "type") == "critic_verdict"]
    return decisions[-1] if decisions else None


def plan_and_write(store, report: Report, evidence: Mapping[str, Any], impact_started_at: datetime,
                   events: Iterable[Any]) -> tuple[FixPlan | NoFix, str]:
    """Run the gate, write fix.json (and fix.patch for tiers 1 and 2), and return the report section."""
    decision = plan_fix(report, evidence, impact_started_at, critic_verdict=last_critic_verdict(events))
    store.write_json("fix.json", {"mode": "dry-run", "pr": isinstance(decision, FixPlan),
                                  **dataclasses.asdict(decision)})
    if isinstance(decision, NoFix):
        return decision, f"\n## Proposed fix (dry run)\n\nNo fix PR: {decision.reason} (gate step {decision.step}).\n"
    lines = [f"\n## Proposed fix (dry run)\n",
             f"Tier {decision.tier}: {TIERS[decision.tier]}. {decision.why}.",
             f"Culprit: {decision.service} {decision.base}...{decision.head} (evidence `{decision.evidence_id}`). "
             f"The fix may touch only: {', '.join(f'`{f}`' for f in decision.files)}.", ""]
    if decision.patch:
        diff = "".join(f"--- a/{f}\n+++ b/{f}\n{p}\n" for f, p in decision.patch.items())
        store.write_text("fix.patch", diff)
        lines += ["```diff", diff.rstrip("\n"), "```", ""]
    else:
        lines += ["A tier-3 fix is written by a model and checked by CI; dry run stops at the plan.", ""]
    lines.append("Nothing was sent to GitHub. A person reviews and merges every fix.")
    return decision, "\n".join(lines) + "\n"
