"""The fork system (experimental): the single investigator with the verifier, plus one fork point.

It asks whether splitting an investigation only loses because of the handoff. The multi-agent system's
specialists start from a short brief; here each fork starts from the investigator's whole conversation, so nothing
it has seen or reasoned is lost.

    trigger    as soon as a propose_hypothesis call leaves at least two hypotheses active (and none already leads
               clearly by the thresholds that gate a conclusion), the investigation forks once, before the
               investigator's next model call: every tool result of that turn is in, so the forks see the whole
               conversation including the proposals.
    forks      k = min(3, active hypotheses) copies of the conversation so far, each told to prove or refute one
               hypothesis. They run concurrently, do not see each other, and write to the one shared ledger.
               Each fork has the investigator's exact instructions and tools, so its request shares the parent's
               prompt prefix (cache-friendly); it may not submit the report or ask for verification.
    budget     the caps are the run's caps, as for every system. Two thirds of the data queries left (after the
               critic's re-check reserve) are split evenly across the forks; the rest stay with the investigator.
    merge      the forks' one-paragraph conclusions are appended to the last tool result of that turn; the
               investigator reads the updated state and goes on to the same verifier and evidence re-check as
               single-verified.

    checkpoint the investigator tends to gather almost its whole budget before proposing anything, which leaves no
               budget to fork. So once a third of the data queries are spent with fewer than two hypotheses
               active, one data tool result carries a note asking for the competing hypotheses now.

The `fork-checkpoint` system is the control: the same investigator and the same checkpoint, without forking. Against
single-verified it measures the checkpoint; against fork it measures the forking.

If the trigger never fires, the run is the fork-checkpoint system's run.
"""

import asyncio
from collections.abc import Awaitable, Callable

from agent_framework import (Agent, ChatContext, ChatMiddleware, Content, FunctionInvocationContext,
                             FunctionMiddleware, Message)

from incident_investigator.application import assessment
from incident_investigator.application.agents.runtime import AgentRuntime, ClientFactory
from incident_investigator.application.baseline import ROLE, _instructions, run_investigator
from incident_investigator.experiments.hybrid import collaboration_tools
from incident_investigator.application.middleware import ToolGuard, UsageTracker, result_text
from incident_investigator.application.recheck import RECHECK_QUERIES
from incident_investigator.application.run_context import RunContext, current_agent
from incident_investigator.application.tools import DATA_TOOLS, data_tools, state_tools
from incident_investigator.domain.confidence import MARGIN_THRESHOLD, P_THRESHOLD
from incident_investigator.domain.events import EventType
from incident_investigator.domain.graph import Task, TaskStatus
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.llm.client import request_options

NAME = "fork"
CONTROL = "fork-checkpoint"
CHECKPOINT_AT = 1 / 3  # of the run's data queries
CHECKPOINT_NOTE = ("\n(Checkpoint: a third of this run's data queries are spent. Propose your competing root-cause "
                   "hypotheses now with propose_hypothesis, at least two, before gathering more evidence; then test "
                   "them.)")
MAX_FORKS = 3
FORK_SHARE = 2 / 3  # of the data queries left after the re-check reserve
MIN_FORK_QUERIES = 3
FORK_MAX_CALLS = 40  # all tool calls per fork, state tools included
TRIGGER_TOOL = "propose_hypothesis"
PARENT_ONLY = frozenset({"submit_report", "verify", "delegate"})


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


def active_count(ctx: RunContext) -> int:
    return sum(1 for r in assessment.scores_payload(ctx.state)["rows"] if r["status"] == "active")


def append_to_last_tool_result(messages: list[Message], notes: str) -> bool:
    """Appends `notes` to the latest tool result in the conversation, in place (the agent loop keeps the list)."""
    for message in reversed(messages):
        if message.role != "tool":
            continue
        for j in range(len(message.contents) - 1, -1, -1):
            c = message.contents[j]
            if c.type == "function_result":
                message.contents[j] = Content.from_function_result(c.call_id, result=result_text(c.result) + notes)
                return True
        return False
    return False


class Forker(ChatMiddleware):
    """On the investigator's agent. Armed by `ForkTrigger`; forks once, before the next model call."""

    def __init__(self, ctx: RunContext, client_factory: ClientFactory, parent_tools: list) -> None:
        self.ctx, self.client_factory, self.parent_tools = ctx, client_factory, parent_tools
        self.armed = self.done = False

    async def process(self, context: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
        if self.armed and not self.done:
            self.armed = False
            await self.maybe_fork(context.messages)
        await call_next()

    async def maybe_fork(self, messages: list[Message]) -> None:
        targets = fork_targets(self.ctx)
        if not targets:
            return
        share = fork_budget(self.ctx, len(targets))
        if share < MIN_FORK_QUERIES:
            return
        self.done = True
        notes = await self.fork(list(messages), targets, share)
        if not append_to_last_tool_result(messages, notes):
            messages.append(Message(role="user", contents=[Content.from_text(notes.strip())]))

    async def fork(self, history: list[Message], targets: list[dict], share: int) -> str:
        ctx, st = self.ctx, self.ctx.state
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


class ForkTrigger(FunctionMiddleware):
    """Arms the forker when a propose_hypothesis call leaves at least two hypotheses active."""

    def __init__(self, forker: Forker) -> None:
        self.forker = forker

    async def process(self, context: FunctionInvocationContext, call_next: Callable[[], Awaitable[None]]) -> None:
        await call_next()
        if (not self.forker.done and context.function.name == TRIGGER_TOOL
                and active_count(self.forker.ctx) >= 2):
            self.forker.armed = True


class ProposeCheckpoint(FunctionMiddleware):
    """Once a third of the data queries are spent with fewer than two hypotheses active, asks for them (once)."""

    def __init__(self, ctx: RunContext) -> None:
        self.ctx, self.done = ctx, False

    async def process(self, context: FunctionInvocationContext, call_next: Callable[[], Awaitable[None]]) -> None:
        await call_next()
        st = self.ctx.state
        if (self.done or context.function.name not in DATA_TOOLS or context.result is None
                or st.usage.tool_calls < st.caps.tool_calls * CHECKPOINT_AT):
            return
        self.done = True
        if active_count(self.ctx) < 2:
            context.result = result_text(context.result) + CHECKPOINT_NOTE


async def run_fork(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None, *,
                   forking: bool = True) -> Report:
    runtime = AgentRuntime(ctx, client_factory, ("critic",), default_options=request_options(ctx.settings))
    try:
        tools = collaboration_tools(ctx, runtime, delegation=False)
        middleware: list = [ProposeCheckpoint(ctx)]
        if forking:
            forker = Forker(ctx, client_factory, tools)
            middleware += [ForkTrigger(forker), forker]
        return await run_investigator(ctx, client_factory, slack, name=NAME if forking else CONTROL,
                                      extra_prompt=("verify",), extra_tools=tools, self_approves=False,
                                      extra_middleware=middleware)
    finally:
        await runtime.aclose()


async def run_fork_checkpoint(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    """The control: the fork system's investigator and checkpoint, without forking."""
    return await run_fork(ctx, client_factory, slack, forking=False)
