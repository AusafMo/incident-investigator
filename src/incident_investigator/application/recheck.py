"""Before the verifier may approve a cause, the queries behind the leader's strongest evidence run again.

Evidence ids hash the query and the records it returned (`domain/evidence.py`), so a re-run that comes back with
the same id returned the same content. That is the whole test: same id = reproduced.

    select    the leader's supporting evidence, strongest effective weight first; keep the first
              `RECHECK_QUERIES` that came from a recorded data-tool call (intake evidence has no query, and web
              search results drift and spend the separate web budget, so neither is re-run)
    re-run    each query again with the connector's per-run cache bypassed, counted against the run's tool-call cap
              like any other query; a re-run is never started once a cap is reached
    compare   same id -> reproduced; another id or no data -> diverged; source error -> error; no budget -> not run

Approval needs every selected item reproduced. Diverged, errored and not-run items all block it: a re-check that
could not run is reported as not verified, never as a pass. Items that reproduced or diverged are remembered for
the rest of the run, so asking the verifier again does not spend the same queries twice. A diverged item stops
blocking once the fresh evidence its re-run returned has been labelled for the same hypothesis; the fresh item is
then the one re-checked.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from incident_investigator.application import assessment
from incident_investigator.application.run_context import RunContext, current_agent
from incident_investigator.domain.events import EventType
from incident_investigator.domain.evidence import ToolStatus

RECHECK_QUERIES = 3
# Re-running a web search spends the web budget and its results legitimately drift.
NOT_RERUNNABLE = frozenset({"search_error"})
# Recorded in tool_outcomes, so "<tool>: ..." is an acceptable missing-evidence item for a failed re-check.
NOT_REPRODUCED, NOT_RUN = "NOT_REPRODUCED", "NOT_RUN"
AGENT = "critic"


class Outcome(StrEnum):
    REPRODUCED = "reproduced"
    DIVERGED = "diverged"
    ERROR = "error"
    NOT_RUN = "not_run"


@dataclass
class ItemCheck:
    evidence_id: str
    tool: str
    outcome: Outcome
    detail: str = ""
    rerun_id: str | None = None

    def line(self) -> str:
        return f"{self.evidence_id} ({self.tool}): {self.outcome}{f', {self.detail}' if self.detail else ''}"


@dataclass
class Recheck:
    target: str
    items: list[ItemCheck] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.items) and all(i.outcome == Outcome.REPRODUCED for i in self.items)

    @property
    def failed_items(self) -> list[ItemCheck]:
        return [i for i in self.items if i.outcome != Outcome.REPRODUCED]

    def describe(self) -> str:
        head = f"Evidence re-check for {self.target}: "
        if not self.items:
            return head + ("NOT VERIFIED: none of its supporting evidence came from a query that can be re-run. "
                           "Approval is refused.")
        verdict = ("every item reproduced." if self.passed else
                   "NOT VERIFIED. Approval is refused while these items stand: "
                   + ", ".join(i.evidence_id for i in self.failed_items) + ".")
        return head + "; ".join(i.line() for i in self.items) + ". " + verdict

    def to_payload(self) -> dict[str, Any]:
        return {"target": self.target, "passed": self.passed,
                "items": [{"evidence_id": i.evidence_id, "tool": i.tool, "outcome": str(i.outcome),
                           "detail": i.detail, "rerun_id": i.rerun_id} for i in self.items]}


def recorded_calls(ctx: RunContext) -> dict[str, dict[str, Any]]:
    """evidence id -> the data-tool call that returned it (connector, tool, args), from this run's tool events plus
    any restored from a checkpoint."""
    calls = dict(ctx.evidence_calls)
    for e in ctx.bus.events:
        p = e.payload
        if e.type == EventType.TOOL_RESULT and p.get("evidence_id") and not p.get("cached") \
                and p.get("status") in (ToolStatus.OK, ToolStatus.PARTIAL) and p.get("connector") != "intake":
            calls.setdefault(p["evidence_id"], {"connector": p["connector"], "tool": p["tool"],
                                                "args": dict(p.get("args") or {})})
    return calls


def eligible(ctx: RunContext) -> bool:
    """Only worth spending queries when approval is otherwise possible: every computed check but the verifier's."""
    checks = assessment.check(ctx.state).checks
    return bool(assessment.board(ctx.state).top) and all(v for k, v in checks.items() if k != "critic_approved")


async def prepare(ctx: RunContext, leader: str) -> Recheck | None:
    """Run the re-check for the leader before the verifier sees it, if approval is possible at all. The result is
    stored on the context, where the verdict tool reads it."""
    ctx.rechecks.clear()
    if not eligible(ctx):
        return None
    return await run(ctx, leader)


async def run(ctx: RunContext, target: str) -> Recheck:
    token = current_agent.set(AGENT)
    try:
        result = Recheck(target=target)
        for eid, call in _candidates(ctx, target):
            result.items.append(await _check(ctx, eid, call))
        ctx.rechecks[target] = result
        return result
    finally:
        current_agent.reset(token)


def approval_block(ctx: RunContext, target: str) -> str | None:
    """Why the verifier may not approve `target`, or None."""
    rc = ctx.rechecks.get(target)
    if rc is None:
        return f"the key evidence for {target} was not re-checked in this verification."
    return None if rc.passed else rc.describe()


def failed(ctx: RunContext, target: str) -> bool:
    """A re-check ran for `target` and did not pass (so the verifier needs a way to decline approval)."""
    rc = ctx.rechecks.get(target)
    return rc is not None and not rc.passed


def _candidates(ctx: RunContext, target: str) -> list[tuple[str, dict[str, Any]]]:
    board = assessment.board(ctx.state)
    row = next((r for r in board.rows if r.hypothesis_id == target), None)
    if row is None:
        return []
    calls = recorded_calls(ctx)
    labelled = {eid for (eid, hid) in ctx.state.board.labels if hid == target}
    out: list[tuple[str, dict[str, Any]]] = []
    for eid, _w in sorted(row.supporting, key=lambda x: (-x[1], x[0])):
        call = calls.get(eid)
        if call is None or call["tool"] in NOT_RERUNNABLE:
            continue
        prior = ctx.recheck_memo.get(eid)
        if prior is not None and prior.outcome == Outcome.DIVERGED and prior.rerun_id in labelled:
            continue  # superseded: its fresh replacement is labelled for this hypothesis and is checked instead
        out.append((eid, call))
        if len(out) == RECHECK_QUERIES:
            break
    return out


async def _check(ctx: RunContext, eid: str, call: dict[str, Any]) -> ItemCheck:
    tool = call["tool"]
    prior = ctx.recheck_memo.get(eid)
    if prior is not None:
        return ItemCheck(eid, tool, prior.outcome, f"{prior.detail} (earlier re-check)".lstrip(), prior.rerun_id)
    ctx.tick_wall()
    if (spent := ctx.state.usage.exceeded(ctx.state.caps)):
        ctx.tool_outcomes.append((tool, NOT_RUN))
        return ItemCheck(eid, tool, Outcome.NOT_RUN, f"{spent} budget exhausted")
    connector = next((c for c in ctx.data.connectors()
                      if c.name == call["connector"] and callable(getattr(c, tool, None))), None)
    if connector is None:
        ctx.tool_outcomes.append((tool, NOT_RUN))
        return ItemCheck(eid, tool, Outcome.NOT_RUN, f"source {call['connector']} is not available")

    # Bypass the per-run cache: a cached answer would "reproduce" without asking the source again.
    saved, connector.cache = connector.cache, {}
    try:
        result = await getattr(connector, tool)(**call["args"])
    finally:
        fresh, connector.cache = connector.cache, saved
        saved.update(fresh)  # later queries see the source's current answer
    if result.cached:
        return ItemCheck(eid, tool, Outcome.ERROR, "the re-run was served from a cache, not the source")
    from incident_investigator.application.tools import _ingest  # local: the verdict tool imports this module

    _ingest(ctx, AGENT, result)  # registers any fresh evidence, counts the query, records the outcome

    if result.status == ToolStatus.ERROR:
        ctx.tool_outcomes.append((tool, NOT_REPRODUCED))
        return ItemCheck(eid, tool, Outcome.ERROR, f"re-run failed ({result.error_kind or result.error})")
    new_id = result.evidence.id if result.evidence is not None else None
    if new_id == eid:
        item = ItemCheck(eid, tool, Outcome.REPRODUCED)
    else:
        ctx.tool_outcomes.append((tool, NOT_REPRODUCED))
        detail = f"re-run returned {new_id}" if new_id else "re-run returned no data"
        item = ItemCheck(eid, tool, Outcome.DIVERGED, detail, new_id)
    ctx.recheck_memo[eid] = item
    return item
