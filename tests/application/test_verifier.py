"""The critic's verification stance, enforced by the verdict tool."""

import pytest

from incident_investigator.application.intent import Refuse
from incident_investigator.application.tools import state_tools
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.domain.hypotheses import Directness, EvidenceLabel, Relation, Strength
from incident_investigator.domain.ledger import GateError
from incident_investigator.domain.taxonomy import FaultCategory
from tests.application.harness import make_ctx
from tests.domain.factories import evidence


async def ctx_with_strong_leader(tmp_path, *, round=1, caps=None):
    ctx = await make_ctx(tmp_path, caps=caps)
    st = ctx.state
    for eid in ("ev:cfg-11111111", "ev:met-22222222", "ev:log-33333333"):
        st.ledger.register_evidence(evidence(eid))
    h1 = st.board.propose("Pool size cut in config", "payments-api", FaultCategory.CONFIG_CHANGE, by="r", round=1)
    h2 = st.board.propose("Slow queries hold connections", "payments-db", FaultCategory.RESOURCE_EXHAUSTION, by="r", round=1)
    for eid, h, rel in (("ev:cfg-11111111", h1.id, Relation.SUPPORTS), ("ev:met-22222222", h1.id, Relation.SUPPORTS),
                        ("ev:log-33333333", h2.id, Relation.CONTRADICTS)):
        st.board.label(EvidenceLabel(evidence_id=eid, hypothesis_id=h, relation=rel, directness=Directness.DIRECT,
                                     strength=Strength.STRONG, rationale="test", labelled_by="r", round=1),
                       set(st.ledger.evidence))
    st.round = round
    ctx.current_task["critic"] = f"T{round}-critic-1"
    return ctx


def verdict_tool(ctx):
    return {f.__name__: f for f in state_tools(ctx, "critic", {"submit_verdict"})}["submit_verdict"]


async def test_passing_gate_refuses_doubt_but_allows_a_named_rival(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path)
    verdict = verdict_tool(ctx)
    with pytest.raises(GateError, match="computed checks pass"):
        verdict("challenge", "H1", failed_check="mechanism", evidence_ids=["ev:cfg-11111111"], gap="unobserved",
                question="Is the pool really capped?", refutes_if="no", ask="observability")
    assert verdict("challenge", "H1", failed_check="rival", evidence_ids=["ev:met-22222222"], gap="rival",
                   question="Is payments-db slow?", refutes_if="normal latency", ask="observability") == "submitted"
    with pytest.raises(GateError, match="already asked"):
        verdict("challenge", "H1", failed_check="rival", evidence_ids=["ev:met-22222222"], gap="rival",
                question="Is payments-db slow?", refutes_if="normal latency", ask="observability")


async def test_final_round_needs_a_decision_unless_the_round_made_progress(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path, round=3, caps=BudgetCaps(rounds=3, extension=True))
    ctx.round_start_leader = ("H1", 0.80)  # no progress this round
    verdict = verdict_tool(ctx)
    with pytest.raises(GateError, match="final round"):
        verdict("challenge", "H1", failed_check="rival", evidence_ids=["ev:met-22222222"], gap="unchecked rival",
                question="Anything else?", refutes_if="no change", ask="change")
    ctx.round_start_leader = ("H2", 0.40)  # the leader changed this round: one more round is earned
    assert verdict("challenge", "H1", failed_check="rival", evidence_ids=["ev:met-22222222"], gap="unchecked rival",
                   question="One more check?", refutes_if="no change", ask="change") == "submitted"


async def test_insufficient_needs_the_missing_evidence(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path)
    verdict = verdict_tool(ctx)
    with pytest.raises(GateError, match="missing evidence"):
        verdict("insufficient", "H1")
    with pytest.raises(GateError, match="never failed"):
        verdict("insufficient", "H1", missing=["query_logs: node CPU steal for the window"])
    ctx.tool_outcomes.append(("query_logs", "NO_DATA"))
    verdict("insufficient", "H1", missing=["query_logs: node CPU steal for the window",
                                           "none_available: hypervisor steal counters"])
    assert isinstance(ctx.submissions["T1-critic-1"], Refuse)


async def test_round_two_caps_the_board_at_three_active_theories(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path, round=2)
    propose = {f.__name__: f for f in state_tools(ctx, "reasoning", {"propose_hypothesis"})}["propose_hypothesis"]
    propose("Kernel upgrade changed TCP defaults", "payments-api", FaultCategory.NOISY_NEIGHBOUR, "payments-db checked: query latency normal")
    with pytest.raises(GateError, match="already active"):
        propose("DNS cache expired", "payments-api", FaultCategory.DNS_FAILURE, "payments-db checked: query latency normal")


async def test_expected_demand_can_still_be_no_incident(tmp_path):
    ctx = await make_ctx(tmp_path)
    st = ctx.state
    st.ledger.register_evidence(evidence("ev:met-44444444"))
    h = st.board.propose("Month-end batch drives load", "payments-api", FaultCategory.DEMAND_CHANGE, by="r", round=1)
    st.board.label(EvidenceLabel(evidence_id="ev:met-44444444", hypothesis_id=h.id, relation=Relation.SUPPORTS,
                                 directness=Directness.DIRECT, strength=Strength.STRONG, rationale="test",
                                 labelled_by="r", round=1), set(st.ledger.evidence))
    st.round = 1
    ctx.current_task["critic"] = "T1-critic-1"
    assert verdict_tool(ctx)("no_incident", h.id, gap="runbook documents this month-end load as normal") == "submitted"


async def test_under_claiming_faces_the_same_rule(tmp_path):
    from incident_investigator.application.tools import state_tools

    ctx = await ctx_with_strong_leader(tmp_path)
    ctx.current_task["single-agent"] = "T1-single-agent-1"
    report = {f.__name__: f for f in state_tools(ctx, "single-agent", {"submit_report"})}["submit_report"]
    with pytest.raises(GateError, match="never failed"):
        report("Pool exhausted.", "inconclusive", missing_evidence=["query_metric: pool wait time for payments-api"])
    assert report("Pool exhausted.", "inconclusive",
                  missing_evidence=["none_available: database server-side connection logs"]) == "submitted"


async def test_convergence_cap_applies_from_half_the_budget(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path, round=1)
    ctx.state.usage.tool_calls = ctx.state.caps.tool_calls // 2
    propose = {f.__name__: f for f in state_tools(ctx, "single-agent", {"propose_hypothesis"})}["propose_hypothesis"]
    propose("Kernel upgrade changed TCP defaults", "payments-api", FaultCategory.NOISY_NEIGHBOUR, "payments-db checked: query latency normal")
    with pytest.raises(GateError, match="already active"):
        propose("DNS cache expired", "payments-api", FaultCategory.DNS_FAILURE, "payments-db checked: query latency normal")
