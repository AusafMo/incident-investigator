"""The hybrid system: one investigator holds the whole investigation in a single context, as the baseline does,
and adds two collaboration tools.

    delegate   sends a scoped deep dive to a specialist worker (observability or change). The worker is the same
               A2A agent the multi-agent system uses; it starts only from the question it is given and returns a
               compressed answer with evidence ids. Its evidence lands in the shared ledger.
    verify     asks the independent verifier for a verdict on the current leader. Only its approval allows a
               conclusive report; the investigator's own claim does not.

It tests the finding from the multi-agent evaluation: cross-source reasoning needs one context, so collaboration
should compress (workers) and check (verifier), not split the theory across peers.
"""

from typing import Annotated, Literal

from pydantic import Field

from incident_investigator.application import assessment, recheck
from incident_investigator.application.agents.runtime import AgentRuntime, ClientFactory
from incident_investigator.application.baseline import run_investigator
from incident_investigator.application.intent import (
    Approve,
    Budget,
    Challenge,
    Inform,
    ProposeHypotheses,
    Refuse,
    RequestEvidence,
)
from incident_investigator.application.run_context import RunContext
from incident_investigator.domain.graph import Task, TaskStatus
from incident_investigator.domain.ledger import GateError
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.llm.client import request_options

NAME = "hybrid"
WORKERS = ("observability", "change")
MAX_VERIFICATIONS = 3
WORKER_CALLS = 8


def collaboration_tools(ctx: RunContext, runtime: AgentRuntime, *, delegation: bool = True) -> list:
    st = ctx.state
    verifications = 0
    # No extension round here: the last verification must decide (an unset round_start_leader made one look earned).
    ctx.extension_used = True

    def task(agent: str, purpose: str) -> Task:
        return st.tasks.add(Task(id=st.tasks.new_id(st.round, agent), agent=agent, round=st.round, purpose=purpose))

    async def delegate(ask: Literal["observability", "change"],
                       question: Annotated[str, Field(min_length=20, description="One scoped question: the services, "
                                                      "window and signal to examine, and what to return")],
                       expected_output: Annotated[str, Field(description="The shape of the answer, e.g. 'yes/no "
                                                             "and the timestamp'")] = "a direct answer with evidence ids") -> str:
        """Send a scoped deep dive to a specialist worker, which reads its sources and returns a compressed answer.
        Use it when a question needs many queries of one kind (logs across many services, every change in a
        window). The worker sees only your question, so make it self-contained."""
        remaining = st.caps.tool_calls - st.usage.tool_calls
        if remaining < WORKER_CALLS + 4:
            raise GateError(f"Only {remaining} data queries left in this run: not enough to delegate. Query directly.")
        t = task(ask, "delegated deep dive")
        intent = RequestEvidence(sender=NAME, recipient=ask, incident_id=st.incident.id, round=st.round,
                                 question=question, discriminates=sorted(st.board.hypotheses) or ["survey"],
                                 expected_output=expected_output, done_criteria="answered with evidence ids or NO_DATA",
                                 budget=Budget(tool_calls=min(WORKER_CALLS, remaining - 4), seconds=180), task_id=t.id)
        reply, _ = await runtime.ask(intent, t.id)
        st.tasks.update(t.id, TaskStatus.DONE if isinstance(reply, Inform) else TaskStatus.FAILED)
        if not isinstance(reply, Inform):
            return f"{ask} returned no answer; query the sources yourself."
        return (f"{ask} answered: {reply.answer}\nReasoning: {reply.reasoning}\nVerified: {reply.verification}\n"
                f"Evidence: {', '.join(reply.evidence_refs) or 'none'}")

    async def verify() -> str:
        """Ask the independent verifier to check the current leading hypothesis. Call it before a conclusive or
        no_incident report, after labelling the evidence. It may approve, challenge with one test, judge that
        nothing is broken, or declare the evidence insufficient."""
        nonlocal verifications
        payload = assessment.scores_payload(st)
        ranked = [row["id"] for row in payload["rows"]]
        if not ranked:
            raise GateError("Propose and label hypotheses before asking for verification.")
        if verifications >= min(MAX_VERIFICATIONS, st.caps.rounds):  # the same cap as the multi-agent rounds
            raise GateError("The verifier has been asked the maximum number of times; write the report on its last verdict.")
        verifications += 1
        st.round = st.usage.rounds = verifications  # the verifier sees "round N of 3" and must decide in the last
        t = task("critic", "verify the leader")
        # Re-run the queries behind the leader's strongest evidence first; the verifier is given the outcome.
        rc = await recheck.prepare(ctx, ranked[0])
        note = "investigator's ranking" + (f". {rc.describe()}" if rc else "")
        msg = ProposeHypotheses(sender=NAME, recipient="critic", incident_id=st.incident.id, round=st.round,
                                ranked=ranked, untested_competitors=payload["untested"], note=note,
                                leader=ranked[0], task_id=t.id)
        verdict, _ = await runtime.ask(msg, t.id)
        st.tasks.update(t.id, TaskStatus.DONE if verdict is not None else TaskStatus.FAILED)
        reply = _verdict_text(verdict)
        if rc is not None and not rc.passed:
            reply += (f"\n{rc.describe()} Label the fresh evidence its re-run returned (if any) in place of the item "
                      f"that did not reproduce, or report inconclusive naming it.")
        return reply

    def _verdict_text(verdict) -> str:
        if isinstance(verdict, Approve) and verdict.target == "no_incident":
            return f"Verifier: nothing is broken ({verdict.checks.get('reason', '')}). Report verdict no_incident."
        if isinstance(verdict, Approve):
            st.critic_approved = True
            return f"Verifier APPROVED {verdict.target} (its key evidence reproduced on re-run). Report verdict conclusive."
        if isinstance(verdict, Challenge):
            return (f"Verifier CHALLENGED {verdict.target}: {verdict.gap}\nTest: {verdict.question}\n"
                    f"Refutes if: {verdict.refutes_if}\nRun that test (or delegate it to {verdict.recipient}), "
                    f"re-label, then verify again ({min(MAX_VERIFICATIONS, st.caps.rounds) - verifications} left).")
        if isinstance(verdict, Refuse):
            return f"Verifier: evidence insufficient. Missing: {verdict.partial}. Report verdict inconclusive with it."
        return "The verifier gave no verdict; report inconclusive unless the evidence is decisive."

    return [delegate, verify] if delegation else [verify]


async def run_hybrid(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    return await _run(ctx, client_factory, slack, name=NAME, delegation=True)


async def run_single_verified(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    """The single agent plus the verifier, without workers: isolates what the verifier alone adds or costs."""
    return await _run(ctx, client_factory, slack, name="single-verified", delegation=False)


async def _run(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None, *, name: str,
               delegation: bool) -> Report:
    roles = (*WORKERS, "critic") if delegation else ("critic",)
    runtime = AgentRuntime(ctx, client_factory, roles, default_options=request_options(ctx.settings))
    try:
        return await run_investigator(ctx, client_factory, slack, name=name,
                                      extra_prompt=("verify", "delegate") if delegation else ("verify",),
                                      extra_tools=collaboration_tools(ctx, runtime, delegation=delegation),
                                      self_approves=False)
    finally:
        await runtime.aclose()
