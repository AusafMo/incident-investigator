"""The default system, single-verified: the single investigator plus an independent verifier.

The investigator holds the whole investigation in one context, as the single-agent baseline does, and has one
more tool:

    verify     asks the verifier (the critic role) for a verdict on the current leader, after re-running the
               queries behind the leader's strongest evidence. Only its approval allows a conclusive report;
               the investigator's own claim does not.

The verifier is a separate MAF agent with its own instructions and context, called in process.
"""

from incident_investigator.application import assessment, recheck
from incident_investigator.application.agents.runtime import AgentRuntime, ClientFactory
from incident_investigator.application.baseline import run_investigator
from incident_investigator.application.intent import Approve, Challenge, ProposeHypotheses, Refuse
from incident_investigator.application.run_context import RunContext
from incident_investigator.domain.graph import Task, TaskStatus
from incident_investigator.domain.ledger import GateError
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.llm.client import request_options

NAME = "single-verified"
# The sender named in the verifier's request ("PROPOSE_HYPOTHESES from hybrid ..."). It predates this module;
# changing it would change the verifier's prompt, the events and every recorded replay.
SENDER = "hybrid"
MAX_VERIFICATIONS = 3


def verify_tool(ctx: RunContext, runtime: AgentRuntime):
    """The `verify` tool, bound to a run and a runtime that can reach the critic."""
    st = ctx.state
    verifications = 0
    # No extension round here: the last verification must decide (an unset round_start_leader made one look earned).
    ctx.extension_used = True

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
        t = st.tasks.add(Task(id=st.tasks.new_id(st.round, "critic"), agent="critic", round=st.round,
                              purpose="verify the leader"))
        # Re-run the queries behind the leader's strongest evidence first; the verifier is given the outcome.
        rc = await recheck.prepare(ctx, ranked[0])
        note = "investigator's ranking" + (f". {rc.describe()}" if rc else "")
        msg = ProposeHypotheses(sender=SENDER, recipient="critic", incident_id=st.incident.id, round=st.round,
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

    return verify


async def run_single_verified(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    """The single agent plus the verifier, without workers: isolates what the verifier alone adds or costs."""
    runtime = AgentRuntime(ctx, client_factory, ("critic",), default_options=request_options(ctx.settings))
    try:
        return await run_investigator(ctx, client_factory, slack, name=NAME, extra_prompt=("verify",),
                                      extra_tools=[verify_tool(ctx, runtime)], self_approves=False)
    finally:
        await runtime.aclose()
