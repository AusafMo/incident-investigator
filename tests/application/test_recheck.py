"""The verifier's evidence re-check: the queries behind the leader's strongest evidence run again before approval."""

import pytest

from incident_investigator.application import recheck
from incident_investigator.application.hybrid import collaboration_tools
from incident_investigator.application.intent import Approve
from incident_investigator.application.tools import data_tools, state_tools
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.domain.events import EventType
from incident_investigator.domain.hypotheses import Directness, EvidenceLabel, Relation, Strength
from incident_investigator.domain.ledger import GateError
from incident_investigator.domain.taxonomy import FaultCategory
from tests.application.harness import EV, make_ctx
from tests.worlds import at

WINDOW = {"start": at(-30), "end": at(40)}
SETUP_CALLS = 3


async def investigated(tmp_path, *, faults=None, caps=None, round=1):
    """A context whose leader H1 rests on evidence from real queries of the test world: the config diff and the pool
    metric support it, the error logs count against the rival H2."""
    ctx = await make_ctx(tmp_path, faults=faults, caps=caps)
    tools = {f.__name__: f for f in data_tools(ctx, "single-verified",
                                               {"observability/metrics", "observability/logs", "change/config"})}
    cfg = EV.search(await tools["compare_versions"]("payments-api", "v2.13.2", "v2.14.0")).group(0)
    met = EV.search(await tools["query_metric"]("payments-api", "db_pool_in_use", **WINDOW)).group(0)
    log = EV.search(await tools["query_logs"]("payments-api", level="ERROR", **WINDOW)).group(0)
    st = ctx.state
    h1 = st.board.propose("Pool size cut in config", "payments-api", FaultCategory.CONFIG_CHANGE, by="r", round=1)
    h2 = st.board.propose("Slow queries hold connections", "payments-db", FaultCategory.RESOURCE_EXHAUSTION,
                          by="r", round=1)
    for eid, h, rel in ((cfg, h1.id, Relation.SUPPORTS), (met, h1.id, Relation.SUPPORTS),
                        (log, h2.id, Relation.CONTRADICTS)):
        st.board.label(EvidenceLabel(evidence_id=eid, hypothesis_id=h, relation=rel, directness=Directness.DIRECT,
                                     strength=Strength.STRONG, rationale="test", labelled_by="r", round=1),
                       set(st.ledger.evidence))
    st.round = round
    ctx.current_task["critic"] = f"T{round}-critic-1"
    assert st.usage.tool_calls == SETUP_CALLS and recheck.eligible(ctx)
    return ctx, {"cfg": cfg, "met": met, "log": log}


def verdict_tool(ctx):
    return {f.__name__: f for f in state_tools(ctx, "critic", {"submit_verdict"})}["submit_verdict"]


def calls_of(ctx, tool):
    return sum(1 for e in ctx.bus.events if e.type == EventType.TOOL_CALLED and e.payload["tool"] == tool)


async def test_reproduced_evidence_allows_approval(tmp_path):
    ctx, ids = await investigated(tmp_path)
    rc = await recheck.prepare(ctx, "H1")
    assert rc.passed and {i.evidence_id for i in rc.items} == {ids["cfg"], ids["met"]}
    # Really asked the sources again (not the per-run cache), and paid for it.
    assert ctx.state.usage.tool_calls == SETUP_CALLS + 2
    assert calls_of(ctx, "query_metric") == 2 and calls_of(ctx, "compare_versions") == 2
    assert verdict_tool(ctx)("approve", "H1") == "submitted"
    assert isinstance(ctx.submissions["T1-critic-1"], Approve)
    # Asking again spends nothing: reproduced items are remembered.
    assert (await recheck.prepare(ctx, "H1")).passed and ctx.state.usage.tool_calls == SETUP_CALLS + 2


async def test_diverging_evidence_blocks_approval_and_names_it(tmp_path):
    # The first metric query returns half the range; the re-run gets all of it, so its content hash differs.
    ctx, ids = await investigated(tmp_path, faults=[{"source": "metrics", "kind": "partial", "times": 1,
                                                     "coverage": 0.5}])
    rc = await recheck.prepare(ctx, "H1")
    assert not rc.passed
    [bad] = rc.failed_items
    assert bad.evidence_id == ids["met"] and bad.outcome == recheck.Outcome.DIVERGED
    assert bad.rerun_id and bad.rerun_id != ids["met"] and bad.rerun_id in ctx.state.ledger.evidence
    verdict = verdict_tool(ctx)
    with pytest.raises(GateError, match=ids["met"]):
        verdict("approve", "H1")
    # Not the final round: the verifier may challenge on the failed item even though the computed checks pass.
    assert verdict("challenge", "H1", failed_check="mechanism", evidence_ids=[ids["met"]], gap="did not reproduce",
                   question="What does db_pool_in_use show on a fresh query?", refutes_if="no saturation refutes H1",
                   ask="observability") == "submitted"


async def test_a_superseded_item_stops_blocking_and_its_replacement_is_checked(tmp_path):
    ctx, ids = await investigated(tmp_path, faults=[{"source": "metrics", "kind": "partial", "times": 1,
                                                     "coverage": 0.5}])
    fresh = (await recheck.prepare(ctx, "H1")).failed_items[0].rerun_id
    ctx.state.board.label(EvidenceLabel(evidence_id=fresh, hypothesis_id="H1", relation=Relation.SUPPORTS,
                                        directness=Directness.DIRECT, strength=Strength.STRONG, rationale="fresh",
                                        labelled_by="r", round=1), set(ctx.state.ledger.evidence))
    rc = await recheck.prepare(ctx, "H1")
    assert rc.passed and fresh in {i.evidence_id for i in rc.items} and ids["met"] not in {i.evidence_id for i in rc.items}


async def test_final_round_failed_recheck_can_end_inconclusive(tmp_path):
    ctx, ids = await investigated(tmp_path, round=3, faults=[{"source": "metrics", "kind": "partial", "times": 1,
                                                              "coverage": 0.5}])
    await recheck.prepare(ctx, "H1")
    missing = [f"query_metric: {ids['met']} did not reproduce on re-run"]
    assert verdict_tool(ctx)("insufficient", "H1", missing=missing) == "submitted"
    report = {f.__name__: f for f in state_tools(ctx, "single-verified", {"submit_report"})}["submit_report"]
    ctx.current_task["single-verified"] = "T1-single-verified-1"
    assert report("Pool cut suspected; key metric did not reproduce.", "inconclusive",
                  missing_evidence=missing) == "submitted"


async def test_exhausted_budget_means_not_verified_never_a_pass(tmp_path):
    ctx, _ = await investigated(tmp_path, caps=BudgetCaps(tool_calls=SETUP_CALLS))
    rc = await recheck.prepare(ctx, "H1")
    assert not rc.passed and rc.items and all(i.outcome == recheck.Outcome.NOT_RUN for i in rc.items)
    assert "NOT VERIFIED" in rc.describe() and "tool_calls budget exhausted" in rc.describe()
    assert ctx.state.usage.tool_calls == SETUP_CALLS  # nothing ran
    with pytest.raises(GateError, match="NOT VERIFIED"):
        verdict_tool(ctx)("approve", "H1")


async def test_recheck_stops_at_the_cap(tmp_path):
    ctx, _ = await investigated(tmp_path, caps=BudgetCaps(tool_calls=SETUP_CALLS + 1))
    rc = await recheck.prepare(ctx, "H1")
    assert [i.outcome for i in rc.items] == [recheck.Outcome.REPRODUCED, recheck.Outcome.NOT_RUN]
    assert ctx.state.usage.tool_calls == ctx.state.caps.tool_calls  # reached, never exceeded
    assert not rc.passed


async def test_no_recheck_no_approval(tmp_path):
    ctx, _ = await investigated(tmp_path)
    with pytest.raises(GateError, match="not re-checked"):
        verdict_tool(ctx)("approve", "H1")


class StubRuntime:
    def __init__(self, reply) -> None:
        self.reply, self.sent = reply, []

    async def ask(self, intent, task_id):
        self.sent.append(intent)
        return self.reply(intent), ""


async def test_verify_gives_the_verifier_the_recheck_outcome(tmp_path):
    ctx, ids = await investigated(tmp_path, faults=[{"source": "metrics", "kind": "partial", "times": 1,
                                                     "coverage": 0.5}])
    runtime = StubRuntime(lambda i: None)
    verify = {f.__name__: f for f in collaboration_tools(ctx, runtime, delegation=False)}["verify"]
    out = await verify()
    assert "Evidence re-check for H1" in runtime.sent[0].note and ids["met"] in runtime.sent[0].note
    assert "NOT VERIFIED" in out and ids["met"] in out
