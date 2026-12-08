"""P4: full investigations with scripted agents: conclusive, challenged, inconclusive and crash recovery."""

import json

from incident_investigator.application.service import investigate
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.domain.events import EventType
from incident_investigator.domain.taxonomy import FaultCategory, Verdict
from incident_investigator.infrastructure.llm.scripted import call, say
from tests.application.harness import EV, offline_settings, scripted, scripted_client
from tests.worlds import at, write_world

WINDOW = {"start": at(-30), "end": at(40)}


def ev(messages, prefix):
    for m in messages:
        for c in m.contents:
            if c.type == "function_result":
                for found in EV.findall(str(c.result)):
                    if found.startswith(f"ev:{prefix}-"):
                        return found
    return f"ev:{prefix}-missing0"


def state_ev(prefix):
    """Find an evidence id in view_state output (reasoning agents read state instead of querying)."""
    return lambda m: ev(m, prefix)


def by_question(routes):
    def respond(messages):
        first = next(c.text for m in messages if m.role == "user" for c in m.contents if c.text)
        for key, responder in routes.items():
            if key in first:
                return responder(messages)
        raise AssertionError(f"no scripted route for: {first[:120]}")
    return respond


PROPOSE = scripted(
    lambda m: call("propose_hypothesis", upstream_considered="dependencies checked: no errors upstream", statement="Config change in v2.14.0 cut the DB pool size", service="payments-api",
                   category="config_change"),
    lambda m: call("propose_hypothesis", upstream_considered="dependencies checked: no errors upstream", statement="Slow queries on payments-db hold connections",
                   service="payments-db", category="resource_exhaustion"),
    lambda m: call("submit_ranking", note="Initial hypotheses from the reported error."),
)
PLAN = scripted(lambda m: call("submit_plan", requests=[
    {"ask": "observability", "question": "Is the payments-api pool saturated, and since when?",
     "discriminates": ["H1", "H2"], "expected_output": "pool usage with evidence ids",
     "done_criteria": "answered with evidence ids", "tool_calls": 4},
    {"ask": "change", "question": "What changed in payments-api deployments and config in the window?",
     "discriminates": ["H1"], "expected_output": "deploys and diffs", "done_criteria": "answered with evidence ids",
     "tool_calls": 4}]))
OBSERVE = scripted(
    lambda m: call("query_metric", service="payments-api", metric="db_pool_in_use", **WINDOW),
    lambda m: call("record_fact", claim="Pool in use pinned at 10 from 10:02.", evidence_ids=[ev(m, "met")]),
    lambda m: call("submit_findings", answer="Saturated from 10:02.", reasoning="Shift from 4 to 10.",
                   verification="Checked db_pool_in_use over the window.", evidence_refs=[ev(m, "met")]),
)
CHANGE = scripted(
    lambda m: call("list_deployments", service="payments-api", **WINDOW),
    lambda m: call("compare_versions", service="payments-api", base="v2.13.2", head="v2.14.0"),
    lambda m: call("record_fact", claim="v2.14.0 changed pool_size from 50 to 10.", evidence_ids=[ev(m, "cfg")]),
    lambda m: call("submit_findings", answer="v2.14.0 cut pool_size 50 to 10, rolled out from 10:01.",
                   reasoning="Diff and rollout timeline.", verification="Read the deployment statuses and diff.",
                   evidence_refs=[ev(m, "cfg"), ev(m, "dep")]),
)


LABEL = scripted(
    lambda m: call("view_state"),
    lambda m: call("label_evidence", labels=[
        {"evidence_id": _ids(m)["cfg"], "hypothesis_id": "H1", "relation": "supports", "directness": "direct",
         "strength": "strong", "rationale": "The diff sets the failing pool size."},
        {"evidence_id": _ids(m)["met"], "hypothesis_id": "H1", "relation": "supports", "directness": "correlated",
         "strength": "strong", "rationale": "Saturation at the new cap."},
        {"evidence_id": _ids(m)["dep"], "hypothesis_id": "H1", "relation": "supports", "directness": "temporal",
         "strength": "strong", "rationale": "Rollout just before errors."},
        {"evidence_id": _ids(m)["cfg"], "hypothesis_id": "H2", "relation": "contradicts", "directness": "direct",
         "strength": "moderate", "rationale": "The cap explains saturation without slow queries."},
        {"evidence_id": "ev:met-00000000", "hypothesis_id": "H2", "relation": "supports", "directness": "direct",
         "strength": "strong", "rationale": "An id no tool returned."},
    ]),
    lambda m: call("submit_ranking", note="H1 leads on direct evidence."),
)


def _ids(messages):
    text = " ".join(str(c.result) for msg in messages for c in msg.contents if c.type == "function_result")
    found = {}
    for eid in EV.findall(text):
        found.setdefault(eid.split(":")[1].split("-")[0], eid)
    return found


def challenge(question, ask="observability", **extra):
    """A verifier challenge under the structured contract: view state, then name a failed check with evidence."""
    return scripted(lambda m: call("view_state"),
                    lambda m: call("submit_verdict", decision="challenge", target="H1", failed_check="rival",
                                   evidence_ids=[_ids(m)["alert"]], gap="A rival is not excluded.", question=question,
                                   refutes_if="normal values refute the rival", ask=ask, **extra))


APPROVE = scripted(lambda m: call("view_state"), lambda m: call("submit_verdict", decision="approve", target="H1"))
REPORT_OK = scripted(lambda m: call("submit_report", summary="v2.14.0 cut the DB pool from 50 to 10; payments-api "
                                    "exhausts it.", verdict="conclusive",
                                    causal_chain=["v2.14.0 sets pool_size 10", "pool saturates", "charges time out"],
                                    actions=[{"action": "Restore pool_size to 50 or roll back v2.14.0",
                                              "rationale": "Removes the cap that saturates."}]))


def factory(routes_by_role):
    return lambda role: scripted_client(routes_by_role[role.name])


def multi_routes(critic=APPROVE, observe=OBSERVE, change=CHANGE, reporter=REPORT_OK, plan=PLAN):
    return {
        "reasoning": by_question({"initial hypotheses": PROPOSE, "label every piece": LABEL}),
        "orchestrator": by_question({"Plan round": plan}),
        "observability": observe, "change": change,
        "reconciler": scripted(lambda m: say("nothing to do")),
        "critic": critic, "reporter": reporter,
    }


async def test_conclusive_in_one_round(tmp_path):
    settings = offline_settings(tmp_path)
    result = await investigate(write_world(tmp_path / "w"), settings, system="multi-agent", client_factory=factory(multi_routes()),
                               connector_timeout=0.05)
    r = result.report
    assert r.verdict == Verdict.CONCLUSIVE
    assert r.root_cause.service == "payments-api" and r.root_cause.category == FaultCategory.CONFIG_CHANGE
    assert r.hypotheses[0].id == "H1" and r.hypotheses[0].probability >= 0.6
    assert {f.claim for f in r.facts} >= {"Pool in use pinned at 10 from 10:02.", "v2.14.0 changed pool_size from 50 to 10."}
    phases = [e.payload["phase"] for e in result.ctx.bus.events if e.type == EventType.PHASE_CHANGED]
    assert phases[:4] == ["hypothesize", "hypothesize", "execute", "score"] and phases[-1] == "done"
    slack = json.loads((result.run_dir / "slack.json").read_text())
    assert len(slack) == 3 and "Root cause found" in slack[-1]["text"]
    # The critic approved only after the leader's key evidence was queried again and reproduced.
    to_critic = [e.payload["intent"] for e in result.ctx.bus.events
                 if e.type == EventType.A2A_MESSAGE and e.payload.get("to") == "critic"]
    assert "every item reproduced" in to_critic[-1]["note"]
    assert any(e.type == EventType.TOOL_CALLED and e.agent == "critic" for e in result.ctx.bus.events)
    for name in ("events.jsonl", "report.json", "report.md", "state.json", "meta.json"):
        assert (result.run_dir / name).exists()


async def test_parallel_dispatch_overlaps(tmp_path):
    result = await investigate(write_world(tmp_path / "w"), offline_settings(tmp_path), system="multi-agent",
                               client_factory=factory(multi_routes()), connector_timeout=0.05)
    seq = [(e.type, e.agent) for e in result.ctx.bus.events]
    starts = [i for i, (t, a) in enumerate(seq) if t == EventType.AGENT_ACTIVATED and a in ("observability", "change")]
    first_done = next(i for i, (t, a) in enumerate(seq)
                      if t == EventType.TASK_UPDATED and a == "orchestrator" and i > starts[0]
                      and result.ctx.bus.events[i].payload["task"]["status"] == "done"
                      and result.ctx.bus.events[i].payload["task"]["agent"] in ("observability", "change"))
    assert len(starts) == 2 and starts[1] < first_done  # both started before either finished


async def test_critic_challenge_drives_a_second_round(tmp_path):
    critic = by_question({
        "round 1)": challenge("Is payments-db query latency normal?", ask="observability"),
        "round 2)": APPROVE,
    })
    plans = []

    def plan(messages):
        plans.append(next(c.text for m in messages if m.role == "user" for c in m.contents if c.text))
        return PLAN(messages)

    routes = multi_routes(critic=critic, plan=plan)
    result = await investigate(write_world(tmp_path / "w"), offline_settings(tmp_path), system="multi-agent", client_factory=factory(routes),
                               connector_timeout=0.05)
    assert result.ctx.state.round == 2
    round_two = [p for p in plans if "Plan round 2" in p]
    assert round_two and "Is payments-db query latency normal?" in round_two[0]
    assert result.report.verdict == Verdict.CONCLUSIVE


async def test_tool_failures_and_round_cap_give_an_honest_inconclusive(tmp_path):
    critic = challenge("Can metrics be read now?", ask="observability")
    failing_observe = scripted(
        lambda m: call("query_metric", service="payments-api", metric="db_pool_in_use", **WINDOW),
        lambda m: call("submit_findings", answer="Metrics unavailable (timeouts).", reasoning="Every call timed out.",
                       verification="Tried db_pool_in_use; circuit opened.", evidence_refs=[]),
    )
    weak_label = scripted(
        lambda m: call("submit_ranking", note="Nothing direct."))
    report = scripted(lambda m: call("submit_report", summary="Could not establish the cause.", verdict="inconclusive",
                                     missing_evidence=["payments-api pool metrics for 09:50-10:30"],
                                     not_checked=["metrics (backend timing out)"]))
    routes = multi_routes(critic=critic, observe=failing_observe, reporter=report)
    routes["reasoning"] = by_question({"initial hypotheses": PROPOSE, "label every piece": weak_label})
    world = write_world(tmp_path / "w", faults=[{"source": "metrics", "kind": "timeout"}])
    result = await investigate(world, offline_settings(tmp_path), system="multi-agent", client_factory=factory(routes),
                               caps=BudgetCaps(rounds=2), connector_timeout=0.05)
    r = result.report
    assert r.verdict == Verdict.INCONCLUSIVE and r.root_cause is None
    assert r.termination_reason == "budget: rounds"
    assert r.missing_evidence == ["payments-api pool metrics for 09:50-10:30"]
    assert any(e.type == EventType.CIRCUIT_OPENED for e in result.ctx.bus.events)


async def test_crashing_agent_still_ends_in_a_report(tmp_path):
    def crash(_m):
        raise RuntimeError("model unavailable")

    routes = multi_routes(change=crash)
    result = await investigate(write_world(tmp_path / "w"), offline_settings(tmp_path), system="multi-agent", client_factory=factory(routes),
                               caps=BudgetCaps(rounds=1), connector_timeout=0.05)
    assert result.report is not None
    assert any("change" in f["what"] for f in result.ctx.state.failures)
    assert any("change" in line for line in result.report.not_checked)


async def test_conclusive_claim_is_downgraded_when_checks_fail(tmp_path):
    # The reporter claims "conclusive" but the critic never approved: the builder enforces inconclusive.
    critic = challenge("Is it really the config?", ask="change")
    routes = multi_routes(critic=critic)
    result = await investigate(write_world(tmp_path / "w"), offline_settings(tmp_path), system="multi-agent", client_factory=factory(routes),
                               caps=BudgetCaps(rounds=1), connector_timeout=0.05)
    assert result.report.verdict == Verdict.INCONCLUSIVE


async def test_critic_can_conclude_no_incident(tmp_path):
    no_incident = scripted(lambda m: call("submit_verdict", decision="no_incident", target="none",
                                          gap="Load matches the documented month-end close; errors are normal."))
    weak = scripted(lambda m: call("submit_ranking", note="Nothing stands out."))
    report = scripted(lambda m: call("submit_report", summary="Expected load; no action.", verdict="no_incident"))
    routes = multi_routes(critic=no_incident, reporter=report)
    routes["reasoning"] = by_question({"initial hypotheses": PROPOSE, "label every piece": weak})
    result = await investigate(write_world(tmp_path / "w"), offline_settings(tmp_path), system="multi-agent", client_factory=factory(routes),
                               connector_timeout=0.05)
    assert result.ctx.state.round == 1
    assert result.report.verdict == Verdict.NO_INCIDENT and result.report.termination_reason == "critic concluded no incident"
