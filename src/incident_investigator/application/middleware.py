"""Agent middleware (MAF's official extension points): budgets, the gate's retry cap, usage and events."""

from collections import Counter
from collections.abc import Awaitable, Callable

from agent_framework import (
    ChatContext,
    ChatMiddleware,
    FunctionInvocationContext,
    FunctionMiddleware,
    MiddlewareTermination,
)

from incident_investigator.application.recheck import AGENT as RECHECK_AGENT, RECHECK_QUERIES
from incident_investigator.application.run_context import RunContext, current_agent
from incident_investigator.application.tools import DATA_TOOLS
from incident_investigator.domain.events import EventType
from incident_investigator.domain.ledger import GateError

GATE_RETRIES = 2


def result_text(result) -> str:
    """A tool result as text. MAF hands function middleware a list of contents; tests may hand a plain string."""
    if isinstance(result, str):
        return result
    if isinstance(result, list):
        return "".join(getattr(c, "text", None) or "" for c in result)
    return "" if result is None else str(result)


class ToolGuard(FunctionMiddleware):
    """Per-agent guard around every tool call.

    - Data tools stop once the run budget or the task's own tool budget is spent.
    - A refused ledger write goes back to the model as an error, at most `GATE_RETRIES` times per
      tool per task; then the model is told to move on, and if it still retries, its loop is ended.
    """

    def __init__(self, ctx: RunContext, agent: str, *, max_calls: int = 10**6, submit_tool: str | None = None) -> None:
        self.ctx = ctx
        self.agent = agent
        self.max_calls = max_calls
        self.submit_tool = submit_tool
        self.all_calls: Counter[str] = Counter()
        self.refusals: Counter[tuple[str, str]] = Counter()
        self.task_calls: Counter[str] = Counter()
        self.task_budget: dict[str, int] = {}
        # Systems with a critic re-run the leader's top evidence before approval (D-51). Hold those queries back
        # from the investigating agents so a run that spends its budget can still be verified.
        self.reserve = RECHECK_QUERIES if ctx.system != "single-agent" and agent != RECHECK_AGENT else 0

    async def process(self, context: FunctionInvocationContext, call_next: Callable[[], Awaitable[None]]) -> None:
        name = context.function.name
        task = self.ctx.task_for(self.agent)
        self.all_calls[task] += 1
        token = current_agent.set(self.agent)
        admitted = False
        try:
            if name in DATA_TOOLS:
                self.ctx.tick_wall()
                caps = self.ctx.state.caps
                used = self.ctx.state.usage.tool_calls + self.ctx.queries_in_flight
                spent = self.ctx.state.usage.exceeded(caps) or ("tool_calls" if used >= caps.tool_calls else None)
                over_task = self.task_calls[task] >= self.task_budget.get(task, 10**6)
                reserved = not spent and self.reserve and used >= caps.tool_calls - self.reserve
                if spent or over_task or reserved:
                    why = (f"run budget exhausted ({spent})" if spent else
                           "the last queries are reserved for the critic's re-check" if reserved else
                           "this task's tool budget is used up")
                    context.result = f"Not run: {why}. Record what you have and submit your findings now."
                    return
                self.task_calls[task] += 1
                # Taken before the call runs: parallel calls finish in any order, and a count read afterwards would
                # make the transcript (and so recorded runs) depend on that order.
                run_left = caps.tool_calls - used - 1 - self.reserve
                self.ctx.queries_in_flight += 1
                admitted = True
            try:
                await call_next()
                if name in DATA_TOOLS and context.result is not None:
                    context.result = result_text(context.result) + f"\n({max(run_left, 0)} data queries left in this run.)"
                left = self.max_calls - self.all_calls[task]
                if self.submit_tool and name != self.submit_tool and left <= 3 and context.result is not None:
                    context.result = result_text(context.result) + (f"\n(Note: {max(left, 0)} tool calls left in this task. "
                                       f"Finish now with {self.submit_tool}.)")
            except GateError as exc:
                self.refusals[(task, name)] += 1
                self.ctx.bus.emit(EventType.LEDGER_REJECTED, agent=self.agent, tool=name, reason=str(exc),
                                  attempt=self.refusals[(task, name)])
                if self.refusals[(task, name)] > GATE_RETRIES + 1:
                    # The model ignored the instruction to move on: end this agent's tool loop.
                    raise MiddlewareTermination(f"{name} refused {self.refusals[(task, name)]} times") from exc
                if self.refusals[(task, name)] > GATE_RETRIES:
                    context.result = (f"Refused again: {exc} Stop retrying {name} for this claim; "
                                      f"continue with what you can support.")
                    return
                raise
        finally:
            if admitted:
                self.ctx.queries_in_flight -= 1
            current_agent.reset(token)


class UsageTracker(ChatMiddleware):
    """Counts tokens against the run budget and emits one usage event per model call."""

    def __init__(self, ctx: RunContext, agent: str) -> None:
        self.ctx = ctx
        self.agent = agent

    async def process(self, context: ChatContext, call_next: Callable[[], Awaitable[None]]) -> None:
        token = current_agent.set(self.agent)
        try:
            await call_next()
        finally:
            current_agent.reset(token)
        usage = getattr(context.result, "usage_details", None) or {}
        prompt = int(usage.get("input_token_count") or 0)
        completion = int(usage.get("output_token_count") or 0)
        self.ctx.state.usage.tokens += prompt + completion
        self.ctx.bus.emit(EventType.LLM_USAGE, agent=self.agent, input_tokens=prompt, output_tokens=completion,
                          cached_tokens=int(usage.get("cache_read_input_token_count") or 0))
