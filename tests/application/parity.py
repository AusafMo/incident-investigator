"""Scripted whole runs of every system, with every model request fingerprinted.

The fingerprints and the normalised outputs were recorded before the core/experiments split
(tests/fixtures/parity.json); test_behaviour_parity asserts they are unchanged. Regenerate the fixture only for an
intended behaviour change: `uv run python -m tests.application.parity`.
"""

import hashlib
import itertools
import json
from pathlib import Path

from agent_framework import ChatMiddleware

import incident_investigator.infrastructure.llm.scripted as scripted_module
from incident_investigator.application.service import investigate
from incident_investigator.application.systems import runner_for
from incident_investigator.infrastructure.llm.client import function_invocation_config
from incident_investigator.infrastructure.llm.replay import _canonical, _canonical_tool, request_key
from incident_investigator.infrastructure.llm.scripted import ScriptedChatClient, call, say
from tests.application.harness import offline_settings, scripted
from tests.application.test_orchestrator import APPROVE, CHANGE, OBSERVE, _ids, by_question, challenge, ev, multi_routes
from tests.worlds import at, write_world

FIXTURE = Path(__file__).parent.parent / "fixtures" / "parity.json"
WINDOW = {"start": at(-30), "end": at(40)}
MODEL = "scripted-model"
RUNS = (("single-verified", "normal"), ("single-verified", "crash"), ("single-agent", "normal"),
        ("hybrid", "normal"), ("fork", "normal"), ("multi-agent", "normal"))
# Systems whose agents run concurrently: their requests and events are compared as multisets.
CONCURRENT = frozenset({"multi-agent", "fork"})
VOLATILE = frozenset({"at", "ts", "thread_ts", "started_at", "wall_seconds"})


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except TypeError:
        if isinstance(value, dict):
            return {k: _jsonable(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [_jsonable(v) for v in value]
        return f"<{type(value).__name__}>"


class RequestTap(ChatMiddleware):
    """Records each request's replay key and a fingerprint of everything sent: messages (with author names),
    instructions, tools and every option."""

    def __init__(self, role: str, sink: list) -> None:
        self.role, self.sink = role, sink

    async def process(self, context, call_next) -> None:
        options = dict(context.options or {})
        full = _canonical(MODEL, context.messages, options)
        full["authors"] = [m.author_name for m in context.messages]
        full["all_options"] = {k: ([_canonical_tool(t) for t in v] if k == "tools" else _jsonable(v))
                               for k, v in sorted(options.items())}
        blob = json.dumps(full, sort_keys=True, default=str, ensure_ascii=False)
        self.sink.append([self.role, request_key(MODEL, context.messages, options),
                          hashlib.sha256(blob.encode()).hexdigest()])
        await call_next()


def _investigator(system: str):
    def weak_label(m):
        ids = _ids(m)
        return call("label_evidence", labels=[
            {"evidence_id": ids["met"], "hypothesis_id": "H1", "relation": "supports", "directness": "correlated",
             "strength": "weak", "rationale": "Saturation."},
            {"evidence_id": ids["dep"], "hypothesis_id": "H2", "relation": "supports", "directness": "temporal",
             "strength": "weak", "rationale": "Timing only."}])

    def strong_label(m):
        ids = _ids(m)
        return call("label_evidence", labels=[
            {"evidence_id": ids["cfg"], "hypothesis_id": "H1", "relation": "supports", "directness": "direct",
             "strength": "strong", "rationale": "The diff sets the failing pool size."},
            {"evidence_id": ids["dep"], "hypothesis_id": "H1", "relation": "supports", "directness": "temporal",
             "strength": "strong", "rationale": "Rollout just before errors."},
            {"evidence_id": ids["cfg"], "hypothesis_id": "H2", "relation": "contradicts", "directness": "direct",
             "strength": "moderate", "rationale": "The cap explains saturation without slow queries."}])

    steps = []
    if system == "hybrid":
        steps.append(lambda m: call("delegate", ask="change",
                                    question="What changed in payments-api deployments and config in the window?"))
    steps += [
        lambda m: call("query_metric", service="payments-api", metric="db_pool_in_use", **WINDOW),
        lambda m: call("list_deployments", service="payments-api", **WINDOW),
        lambda m: call("compare_versions", service="payments-api", base="v2.13.2", head="v2.14.0"),
        lambda m: call("propose_hypothesis", upstream_considered="dependencies checked: no errors upstream",
                       statement="Config change in v2.14.0 cut the DB pool size", service="payments-api",
                       category="config_change"),
        lambda m: call("propose_hypothesis", upstream_considered="dependencies checked: no errors upstream",
                       statement="Slow queries on payments-db hold connections", service="payments-db",
                       category="resource_exhaustion"),
        weak_label,  # two weak leads: the fork system forks here
        strong_label,
        lambda m: call("record_fact", claim="v2.14.0 changed pool_size from 50 to 10.", evidence_ids=[ev(m, "cfg")]),
    ]
    if system != "single-agent":
        steps += [lambda m: call("verify")] * 3
    steps.append(lambda m: call("submit_report", summary="v2.14.0 cut the DB pool from 50 to 10.", verdict="conclusive",
                                causal_chain=["v2.14.0 sets pool_size 10", "pool saturates", "charges time out"],
                                actions=[{"action": "Restore pool_size to 50", "rationale": "Removes the cap."}]))
    lead = scripted(*steps)

    def is_fork(message) -> bool:
        return message.role == "user" and any(c.text and c.text.startswith("FORK") for c in message.contents)

    def respond(messages):
        if any(is_fork(m) for m in messages):
            if is_fork(messages[-1]):
                return call("query_metric", service="payments-db", metric="db_query_p99_ms", **WINDOW)
            return say("UNCLEAR: one query run; see the evidence above.")
        return lead(messages)
    return respond


def _routes(system: str, variant: str) -> dict:
    if system == "multi-agent":
        return multi_routes(critic=by_question({"round 1)": challenge("Is payments-db query latency normal?"),
                                                "round 2)": APPROVE}))
    if variant == "crash":
        def critic(_m):
            raise RuntimeError("model unavailable")
    else:  # no verdict, then a challenge, then approval
        critic = by_question({"round 1)": lambda m: say("Not sure yet."),
                              "round 2)": challenge("Is payments-db query latency normal?"),
                              "round 3)": APPROVE})
    return {"single-agent": _investigator(system), "critic": critic, "change": CHANGE, "observability": OBSERVE}


def _normalise(value):
    if isinstance(value, dict):
        return {k: "<volatile>" if k in VOLATILE else _normalise(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalise(v) for v in value]
    return value


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


async def run(system: str, variant: str, tmp_path: Path) -> dict:
    """One scripted run: its request fingerprints and digests of its normalised outputs."""
    scripted_module._call_ids = itertools.count(1)  # tool-call ids are part of the requests
    requests: list = []
    routes = _routes(system, variant)

    def factory(role):
        return ScriptedChatClient(routes[role.name], middleware=[RequestTap(role.name, requests)],
                                  function_invocation_configuration=function_invocation_config())

    result = await investigate(write_world(tmp_path / "w"), offline_settings(tmp_path), system=system,
                               runner=runner_for(system), client_factory=factory, connector_timeout=0.05,
                               run_id=f"parity-{system}-{variant}")
    d = result.run_dir
    events = [_normalise(json.loads(line)) for line in (d / "events.jsonl").read_text().splitlines()]
    if system in CONCURRENT:
        requests = sorted(requests)
        events = sorted(json.dumps({k: v for k, v in e.items() if k != "seq"}, sort_keys=True) for e in events)
    return {
        "verdict": str(result.report.verdict),
        "requests": requests,
        "outputs": {
            "events": _digest(events),
            "report.json": _digest(_normalise(json.loads((d / "report.json").read_text()))),
            # The fix-PR dry run (D-56) appends its own section; everything before it must not change.
            "report.md": _digest((d / "report.md").read_text().split("\n## Proposed fix (dry run)")[0]),
            "state.json": _digest(_normalise(json.loads((d / "state.json").read_text()))),
            "slack.json": _digest(_normalise(json.loads((d / "slack.json").read_text()))),
        },
    }


if __name__ == "__main__":
    import asyncio
    import tempfile

    async def main() -> None:
        out = {}
        for system, variant in RUNS:
            with tempfile.TemporaryDirectory() as tmp:
                out[f"{system}/{variant}"] = await run(system, variant, Path(tmp))
        FIXTURE.write_text(json.dumps(out, indent=1) + "\n")
        print(f"wrote {FIXTURE}: {sum(len(r['requests']) for r in out.values())} requests over {len(out)} runs")

    asyncio.run(main())
