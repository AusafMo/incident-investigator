"""Validate held-out worlds against docs/EVAL_PROTOCOL.md §3.1-3.2, independently of any agent.

    uv run python scripts/scenarios/validate.py [hx-01 ...]      # default: every hx-* world

Checks per world: scale and realism counts, answer-sheet sanity, and that every key-evidence item is reachable with
status OK through the same connectors and synthetic upstreams the agents use. Checks across worlds: the fault and
difficulty matrix, the share of worlds where the origin is not the first alerting service, and the NO_DATA share.
Exits non-zero on any failure.
"""

import asyncio
import json
import sys
from collections import Counter

from heldout import CONCLUSIVE, DIFFICULTY, INCONCLUSIVE, NO_INCIDENT
from kit import ROOT

from incident_investigator.domain.evidence import ToolStatus
from incident_investigator.domain.taxonomy import FaultCategory
from incident_investigator.infrastructure.connectors.registry import build_data_plane
from incident_investigator.simulation.upstreams import asgi_transports, build_upstreams, repo_map
from incident_investigator.simulation.world import World

LIMITS = {"services": (40, 60), "log_lines": (20_000, 60_000), "series": (500, 1500), "span_share": (0.40, 1.0),
          "deploys": (15, 30), "flags": (5, 10), "object_changes": (10, 20)}


def measure(world: World, sid: str) -> dict:
    by_obj = Counter((o.kind, o.name) for o in world.objects)
    return {"services": len(world.context.services), "log_lines": len(world.logs), "series": len(world.series),
            "span_share": round(len({s.service for s in world.spans}) / len(world.context.services), 2),
            "deploys": sum(1 for d in world.deployments if (world.incident.impact_started_at - d.created_at).days < 3),
            "flags": len(world.flags), "object_changes": sum(n - 1 for n in by_obj.values()),
            "tool_fault_rules": len([f for f in world.faults if f.kind != "no_data"]),
            "no_data": any(f.kind == "no_data" for f in world.faults)}


async def reachable(world: World, item: dict, start: str, end: str) -> str | None:
    """None if the key-evidence item is returned with status OK by a real tool; otherwise the reason."""
    upstreams = build_upstreams(world, timeout_delay=0.01)
    plane = build_data_plane(base_urls=upstreams.base_urls, repos=repo_map(world), transports=asgi_transports(upstreams),
                             timeout=1.0, attempts=4, breaker_threshold=99)
    try:
        kind, needle, svc = item["kind"], item["contains"].lower(), item.get("service")
        if kind == "logs":  # reachable if a natural query finds it: unfiltered, then by level, as an engineer would
            for level in (None, "ERROR", "WARN"):
                result = await plane.logs.query_logs(svc, start, end, level=level)
                if result.evidence and needle in (result.evidence.summary + json.dumps(result.evidence.records, default=str)).lower():
                    break
        elif kind == "metrics":
            result = await plane.metrics.query_metric(svc, item["contains"], start, end)
        elif kind == "flags":
            result = await plane.flags.flag_history(start, end, service=svc)
        elif kind == "context":
            result = await plane.context.baselines(svc)
        elif kind == "config" and "changes" in item:
            result = await plane.kubernetes.object_changes(start, end, kind=item["changes"])
        elif kind == "config" and "object" in item:
            result = await plane.kubernetes.describe_object(*item["object"])
        elif kind == "config":
            refs = [d.ref for d in sorted(world.deployments, key=lambda d: d.created_at) if d.service == svc]
            base = refs[refs.index(item["head"]) - 1]
            result = await plane.diffs.compare_versions(svc, base, item["head"])
        else:
            return f"no reachability check for kind {kind}"
        if result.status != ToolStatus.OK or result.evidence is None:
            return f"{kind} for {svc}: status {result.status} {result.error or ''}"
        text = (result.evidence.summary + json.dumps(result.evidence.records, default=str)).lower()
        return None if needle in text else f"{kind} for {svc}: {needle!r} not in the result"
    finally:
        await plane.aclose()


async def validate(sid: str) -> tuple[dict, list[str]]:
    world = World.load(ROOT / "scenarios" / sid)
    truth = json.loads((ROOT / "ground_truth" / f"{sid}.json").read_text())
    stats, errors = measure(world, sid), []
    for key, (lo, hi) in LIMITS.items():
        if not lo <= stats[key] <= hi:
            errors.append(f"{key} = {stats[key]}, expected {lo}..{hi}")
    if not 1 <= stats["tool_fault_rules"] <= 3:
        errors.append(f"tool_fault_rules = {stats['tool_fault_rules']}, expected 1..3")
    names = {s.name for s in world.context.services}
    accept = ([truth["root_cause"]] if truth.get("root_cause") else []) + truth.get("accept", [])
    for pair in accept:
        if pair["service"] not in names:
            errors.append(f"accepted service {pair['service']} not in the catalogue")
        if pair["category"] not in {c.value for c in FaultCategory}:
            errors.append(f"unknown category {pair['category']}")
    if truth.get("partial"):
        errors.append("partial list must be empty")
    if len({k["kind"] for k in truth["key_evidence"]}) < (2 if truth["verdict"] == "conclusive" else 1):
        errors.append("key evidence needs at least two kinds")
    window = [p[0] for s in world.series for p in s.points]
    if not min(window) <= world.incident.impact_started_at <= max(window):
        errors.append("impact time outside the metric window")
    start = min(window).isoformat().replace("+00:00", "Z")
    end = max(window).isoformat().replace("+00:00", "Z")
    for item in truth["key_evidence"]:
        if (why := await reachable(world, item, start, end)) is not None:
            errors.append(f"key evidence unreachable: {why}")
    stats |= {"verdict": truth["verdict"], "category": (truth.get("root_cause") or {}).get("category"),
              "difficulty": truth.get("difficulty"),
              "origin_is_first_alert": truth.get("origin") == truth.get("first_alert_service"),
              "movers": len(truth.get("movers", []))}
    if not 3 <= stats["movers"] <= 5:
        errors.append(f"movers = {stats['movers']}, expected 3..5")
    return stats, errors


async def main(ids: list[str]) -> int:
    ids = ids or sorted(p.name for p in (ROOT / "scenarios").iterdir() if p.name.startswith("hx-"))
    rows, failed = [], 0
    for sid in ids:
        stats, errors = await validate(sid)
        rows.append(stats)
        for e in errors:
            print(f"FAIL {sid}: {e}")
        failed += bool(errors)
    conclusive = [r for r in rows if r["verdict"] == "conclusive"]
    checks = {
        "categories": Counter(r["category"] for r in conclusive) == Counter(CONCLUSIVE),
        "verdicts": Counter(r["verdict"] for r in rows) == Counter(
            {"conclusive": sum(CONCLUSIVE.values()), "no_incident": NO_INCIDENT, "inconclusive": INCONCLUSIVE}),
        "difficulty": Counter(r["difficulty"] for r in rows) == Counter(DIFFICULTY),
        "origin_not_first_alert >= 60%": sum(not r["origin_is_first_alert"] for r in conclusive) / len(conclusive) >= 0.6,
        "no_data = 20%": sum(r["no_data"] for r in rows) == round(0.2 * len(rows)),
    } if len(rows) == 30 else {}
    for name, ok in checks.items():
        print(f"{'ok  ' if ok else 'FAIL'} matrix: {name}")
        failed += not ok
    keys = ["services", "log_lines", "series", "span_share", "deploys", "flags", "object_changes", "tool_fault_rules", "movers"]
    print("\nmeasured ranges over", len(rows), "worlds:")
    for k in keys:
        values = [r[k] for r in rows]
        print(f"  {k:18} {min(values)} .. {max(values)}")
    if conclusive:
        print(f"  origin != first alert: {sum(not r['origin_is_first_alert'] for r in conclusive)}/{len(conclusive)}")
    print(f"  no_data worlds: {sum(r['no_data'] for r in rows)}/{len(rows)}")
    print("\nVALID" if not failed else f"\n{failed} failure(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
