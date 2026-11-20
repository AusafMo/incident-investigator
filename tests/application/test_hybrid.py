"""The hybrid's collaboration tools: delegation returns a worker's compressed answer; only the verifier approves."""

import pytest

from incident_investigator.application.hybrid import MAX_VERIFICATIONS, collaboration_tools
from incident_investigator.application.intent import Approve, Challenge, Inform, Refuse
from incident_investigator.domain.ledger import GateError
from tests.application.test_verifier import ctx_with_strong_leader


class StubRuntime:
    def __init__(self, reply) -> None:
        self.reply, self.sent = reply, []

    async def ask(self, intent, task_id):
        self.sent.append(intent)
        return self.reply(intent), ""


def tools(ctx, reply):
    runtime = StubRuntime(reply)
    return {f.__name__: f for f in collaboration_tools(ctx, runtime)}, runtime


async def test_delegate_returns_the_workers_answer_with_its_budget(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path)
    t, runtime = tools(ctx, lambda i: Inform(sender=i.recipient, recipient="hybrid", incident_id=i.incident_id,
                                             round=1, answer="Yes, the pool size was cut to 10 at 10:01",
                                             reasoning="the diff sets it", verification="read the diff",
                                             evidence_refs=["ev:cfg-11111111"]))
    out = await t["delegate"]("change", "Did any config change on payments-api lower the pool size before 10:05?")
    assert "pool size was cut" in out and "ev:cfg-11111111" in out
    assert runtime.sent[0].recipient == "change" and runtime.sent[0].budget.tool_calls == 8


async def test_only_the_verifier_approves(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path)
    common = dict(sender="critic", recipient="hybrid", incident_id="INC-1", round=1)
    t, _ = tools(ctx, lambda i: Challenge(target="H1", gap="rival untested", question="Is payments-db slow?",
                                          refutes_if="slow queries refute H1", **common))
    assert "CHALLENGED" in await t["verify"]() and not ctx.state.critic_approved
    t, _ = tools(ctx, lambda i: Approve(target="H1", checks={"mechanism": True}, **common))
    assert "APPROVED" in await t["verify"]() and ctx.state.critic_approved


async def test_verification_is_capped_and_insufficient_is_reported(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path)
    t, _ = tools(ctx, lambda i: Refuse(performative="FAILURE", reason="evidence insufficient", partial="node clock",
                                       sender="critic", recipient="hybrid", incident_id="INC-1", round=1))
    for n in range(MAX_VERIFICATIONS):
        assert "insufficient" in await t["verify"]()
        assert ctx.state.round == n + 1
    with pytest.raises(GateError, match="maximum"):
        await t["verify"]()


async def test_the_last_verification_must_decide(tmp_path):
    from incident_investigator.application.tools import state_tools

    ctx = await ctx_with_strong_leader(tmp_path)
    collaboration_tools(ctx, StubRuntime(lambda i: None))
    ctx.state.round = MAX_VERIFICATIONS
    verdict = {f.__name__: f for f in state_tools(ctx, "critic", {"submit_verdict"})}["submit_verdict"]
    with pytest.raises(GateError, match="final round"):
        verdict("challenge", "H1", failed_check="rival", evidence_ids=["ev:met-22222222"], gap="rival untested",
                question="Is payments-db slow?", refutes_if="slow queries", ask="observability")


async def test_a_conclusive_claim_without_approval_is_downgraded(tmp_path):
    from incident_investigator.application.report_builder import build_report

    ctx = await ctx_with_strong_leader(tmp_path)
    narrative = {"summary": "Pool size cut.", "verdict": "conclusive", "causal_chain": ["config", "pool", "errors"],
                 "actions": [], "missing_evidence": [], "ruled_out": [], "not_checked": [], "lessons": []}
    assert build_report(ctx.state, system="hybrid", narrative=narrative, termination_reason="t").verdict == "inconclusive"
    ctx.state.critic_approved = True
    assert build_report(ctx.state, system="hybrid", narrative=narrative, termination_reason="t").verdict == "conclusive"


async def test_single_verified_has_only_the_verifier(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path)
    names = [f.__name__ for f in collaboration_tools(ctx, StubRuntime(lambda i: None), delegation=False)]
    assert names == ["verify"]
