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

from incident_investigator.application.a2a_runtime import A2ARuntime
from incident_investigator.application.agents.runtime import AgentRuntime, ClientFactory
from incident_investigator.application.baseline import run_investigator
from incident_investigator.application.intent import Budget, Inform, RequestEvidence
from incident_investigator.application.run_context import RunContext
from incident_investigator.application.verification import MAX_VERIFICATIONS, verify_tool
from incident_investigator.domain.graph import Task, TaskStatus
from incident_investigator.domain.ledger import GateError
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.llm.client import request_options

NAME = "hybrid"
WORKERS = ("observability", "change")
WORKER_CALLS = 8

__all__ = ["MAX_VERIFICATIONS", "NAME", "WORKERS", "collaboration_tools", "run_hybrid"]


def collaboration_tools(ctx: RunContext, runtime: AgentRuntime, *, delegation: bool = True) -> list:
    st = ctx.state
    verify = verify_tool(ctx, runtime)  # also turns off the extension round: the last verification must decide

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

    return [delegate, verify] if delegation else [verify]


async def run_hybrid(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    runtime = A2ARuntime(ctx, client_factory, (*WORKERS, "critic"), default_options=request_options(ctx.settings))
    try:
        return await run_investigator(ctx, client_factory, slack, name=NAME, extra_prompt=("verify", "delegate"),
                                      extra_tools=collaboration_tools(ctx, runtime), self_approves=False)
    finally:
        await runtime.aclose()
