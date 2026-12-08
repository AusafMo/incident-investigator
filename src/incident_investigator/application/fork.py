"""The fork system (experimental): the single investigator with the verifier, plus one fork point.

It asks whether splitting an investigation only loses because of the handoff. The multi-agent system's
specialists start from a short brief; here each fork starts from the investigator's whole conversation, so nothing
it has seen or reasoned is lost.

    trigger    after the investigator labels evidence, once at least two hypotheses are active and none leads
               clearly (the same probability and margin thresholds that gate a conclusion), the investigation forks
               once.
    forks      k = min(3, active hypotheses) copies of the conversation so far, each told to prove or refute one
               hypothesis. They run concurrently, do not see each other, and write to the one shared ledger.
               Each fork has the investigator's exact instructions and tools, so its request shares the parent's
               prompt prefix (cache-friendly); it may not submit the report or ask for verification.
    budget     the caps are the run's caps, as for every system. Two thirds of the data queries left (after the
               critic's re-check reserve) are split evenly across the forks; the rest stay with the investigator.
    merge      the forks' one-paragraph conclusions are appended to the tool result that triggered the fork; the
               investigator reads the updated state and goes on to the same verifier and evidence re-check as
               single-verified.

If the trigger never fires, the run is the single-verified system's run.
"""

import asyncio
from collections.abc import Awaitable, Callable

from agent_framework import Agent, ChatContext, ChatMiddleware, FunctionInvocationContext, FunctionMiddleware, Message

from incident_investigator.application import assessment
from incident_investigator.application.agents.runtime import AgentRuntime, ClientFactory
from incident_investigator.application.baseline import ROLE, _instructions, run_investigator
from incident_investigator.application.hybrid import collaboration_tools
from incident_investigator.application.middleware import ToolGuard, UsageTracker
from incident_investigator.application.recheck import RECHECK_QUERIES
from incident_investigator.application.run_context import RunContext, current_agent
from incident_investigator.application.tools import data_tools, state_tools
from incident_investigator.domain.confidence import MARGIN_THRESHOLD, P_THRESHOLD
from incident_investigator.domain.events import EventType
from incident_investigator.domain.graph import Task, TaskStatus
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.llm.client import request_options

NAME = "fork"
MAX_FORKS = 3
FORK_SHARE = 2 / 3  # of the data queries left after the re-check reserve
MIN_FORK_QUERIES = 3
FORK_MAX_CALLS = 40  # all tool calls per fork, state tools included
TRIGGER_TOOL = "label_evidence"
PARENT_ONLY = frozenset({"submit_report", "verify", "delegate"})


class HistoryTap(ChatMiddleware):
    """Keeps the messages of the investigator's latest model call: the conversation a fork starts from."""

    def __init__(self) -> None:
        self.messages: list[Message] = []

    async def process(self, context: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
        self.messages = list(context.messages)
        await call_next()


class ParentOnly(FunctionMiddleware):
    """A fork may not write the report or ask for verification; it answers in text instead."""

    async def process(self, context: FunctionInvocationContext, call_next: Callable[[], Awaitable[None]]) -> None:
        if context.function.name in PARENT_ONLY:
            context.result = ("Not run: you are a fork. Do not write the report or ask for verification; reply with "
                              "your conclusion as plain text.")
            return
        await call_next()


def fork_targets(ctx: RunContext) -> list[dict]:
    """The hypotheses to fork on, or [] when the trigger does not hold."""
    rows = [r for r in assessment.scores_payload(ctx.state)["rows"] if r["status"] == "active"]
    if len(rows) < 2:
        return []
    board = assessment.board(ctx.state)
    top = board.top
    if top and top.probability >= P_THRESHOLD and board.margin >= MARGIN_THRESHOLD:
        return []  # a clear leader: nothing to split
    return rows[:MAX_FORKS]


def fork_budget(ctx: RunContext, k: int) -> int:
    st = ctx.state
    left = st.caps.tool_calls - st.usage.tool_calls - RECHECK_QUERIES
    return int(left * FORK_SHARE) // k if k else 0


def _instruction(row: dict, others: list[str], i: int, k: int, share: int) -> str:
    return (f"FORK {i} of {k}. From this point the investigation has been forked: {k} copies of you, each with the "
            f"conversation above, now test one hypothesis each, in parallel. Yours is {row['id']} "
            f"({row['service']}, {row['category']}): {row['statement']}\n"
            f"Find the evidence that proves or refutes {row['id']}; prefer queries that separate it from "
            f"{', '.join(others) or 'the alternatives'}. Record facts and label evidence as usual: the ledger is shared "
            f"with the other forks and with the lead investigator. You have {share} data queries. Do not write the "
            f"report or ask for verification. When you are done, reply in at most five lines: SUPPORTED, REFUTED or "
            f"UNCLEAR, the key evidence ids, and what is still untested.")


def _text(result) -> str:
    """A tool result as text: MAF hands function middleware a list of contents, tests may hand a plain string."""
    if isinstance(result, str):
        return result
    if isinstance(result, list):
        return "".join(getattr(c, "text", None) or "" for c in result)
    return "" if result is None else str(result)


class Forker(FunctionMiddleware):
    """On the investigator's agent: forks once, after a label_evidence call, when the trigger holds."""

    def __init__(self, ctx: RunContext, client_factory: ClientFactory, tap: HistoryTap, parent_tools: list) -> None:
        self.ctx, self.client_factory, self.tap, self.parent_tools = ctx, client_factory, tap, parent_tools
        self.done = False

    async def process(self, context: FunctionInvocationContext, call_next: Callable[[], Awaitable[None]]) -> None:
        await call_next()
        if self.done or context.function.name != TRIGGER_TOOL or not self.tap.messages:
            return
        targets = fork_targets(self.ctx)
        if not targets:
            return
        share = fork_budget(self.ctx, len(targets))
        if share < MIN_FORK_QUERIES:
            return
        self.done = True
        notes = await self.fork(targets, share)
        context.result = _text(context.result) + notes

    async def fork(self, targets: list[dict], share: int) -> str:
        ctx, st = self.ctx, self.ctx.state
        history = list(self.tap.messages)
        ids = [r["id"] for r in targets]

        async def one(i: int, row: dict) -> tuple[str, str]:
            name = f"fork-{row['id']}"
            task = st.tasks.add(Task(id=st.tasks.new_id(st.round, name), agent=name, round=st.round,
                                     purpose=f"fork: test {row['id']}"))
            ctx.current_task[name] = task.id
            guard = ToolGuard(ctx, name, max_calls=FORK_MAX_CALLS)
            guard.task_budget[task.id] = share
            tools = data_tools(ctx, name, set(ROLE.data)) + state_tools(ctx, name, set(ROLE.state)) + self.parent_tools
            agent = Agent(self.client_factory(ROLE), name=name, instructions=_instructions("verify"), tools=tools,
                          middleware=[ParentOnly(), guard, UsageTracker(ctx, name)],
                          default_options=request_options(ctx.settings))
            ctx.bus.emit(EventType.AGENT_ACTIVATED, agent=name, task_id=task.id, forked_from=NAME,
                         hypothesis=row["id"], query_budget=share)
            token = current_agent.set(name)
            try:
                others = [h for h in ids if h != row["id"]]
                response = await agent.run([*history, Message(role="user", contents=[_instruction(row, others, i, len(targets), share)])])
                text = (response.text or "").strip() or "(no conclusion given)"
                st.tasks.update(task.id, TaskStatus.DONE)
            except Exception as exc:  # a failed fork leaves its evidence in the ledger; the others still count
                st.failures.append({"what": name, "error": f"{type(exc).__name__}: {exc}"[:300]})
                st.tasks.update(task.id, TaskStatus.FAILED)
                text = f"(fork failed: {type(exc).__name__})"
            finally:
                current_agent.reset(token)
            return name, text[:900]

        results = await asyncio.gather(*(one(i, row) for i, row in enumerate(targets, 1)))
        ctx.tick_wall()
        lines = "\n".join(f"- {name}: {text}" for name, text in results)
        return (f"\n\n[Forked] While this ran, {len(targets)} forks of you, each starting from your conversation up to "
                f"here, tested one hypothesis each ({', '.join(ids)}) with {share} data queries apiece, writing to the "
                f"shared ledger. Their conclusions:\n{lines}\nRead view_state for the updated evidence and scores, then "
                f"continue; ask for verification when the leader is ready.")


async def run_fork(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    runtime = AgentRuntime(ctx, client_factory, ("critic",), default_options=request_options(ctx.settings))
    try:
        tools = collaboration_tools(ctx, runtime, delegation=False)
        tap = HistoryTap()
        forker = Forker(ctx, client_factory, tap, tools)
        return await run_investigator(ctx, client_factory, slack, name=NAME, extra_prompt=("verify",),
                                      extra_tools=tools, self_approves=False, extra_middleware=[forker, tap])
    finally:
        await runtime.aclose()
