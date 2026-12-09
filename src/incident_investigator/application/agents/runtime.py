"""Builds MAF agents for named roles and sends typed intents to them, in process.

One task per agent at a time (a lock per agent), so "the task an agent is working on" is always
well defined for its tools. A failed agent call is retried once; a second failure is raised to the
caller, which records it and carries on.

The core systems need only the verifier, called directly here. The experimental multi-agent team serves
every role over A2A (`incident_investigator.experiments.runtime.A2ARuntime`); it overrides only how an
agent is connected and how one intent is sent, so the retry, nudge and event logic is shared.

The direct call does what the A2A executor does with a message: the intent is serialised and parsed again,
rendered as the agent's one user message, and run in a fresh session; an agent error becomes a failed task
carrying the error's text. The model receives the same request either way (tests/fixtures/parity.json).
"""

import asyncio
from collections.abc import Callable, Iterable
from typing import Any, ClassVar

from agent_framework import Agent

from incident_investigator.application.agents.roster import CORE_ROLES, CORE_SUBMIT_TOOL, Role, instructions
from incident_investigator.application.intent import (
    Intent,
    IntentError,
    RequestEvidence,
    dump_intent,
    intent_json,
    parse_intent,
    render_intent,
)
from incident_investigator.application.middleware import ToolGuard, UsageTracker
from incident_investigator.application.run_context import RunContext, current_agent
from incident_investigator.application.tools import data_tools, state_tools
from incident_investigator.domain.events import EventType

ClientFactory = Callable[[Role], Any]

# Task states as A2A names them, so both transports report an outcome the same way.
COMPLETED, FAILED, REJECTED = "TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_REJECTED"


class AgentFailure(RuntimeError):
    """An agent failed twice on the same task."""


class _TaskFailed(RuntimeError):
    pass


class AgentRuntime:
    """Role agents called in process. A subclass changes the transport by overriding `_connect`, `_send`
    and `aclose`, and the roles it can build by overriding `ROLES` and `SUBMIT_TOOL`."""

    ROLES: ClassVar[dict[str, Role]] = CORE_ROLES
    SUBMIT_TOOL: ClassVar[dict[str, str]] = CORE_SUBMIT_TOOL

    def __init__(self, ctx: RunContext, client_factory: ClientFactory, roles: Iterable[str] | None = None, *,
                 timeout: float | None = None, default_options: dict[str, Any] | None = None) -> None:
        self.ctx = ctx
        self.timeout = timeout if timeout is not None else ctx.settings.agent_max_seconds
        self.agents: dict[str, Agent] = {}
        self.guards: dict[str, ToolGuard] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        for name in (tuple(self.ROLES) if roles is None else roles):
            role = self.ROLES[name]
            guard = ToolGuard(ctx, name, max_calls=role.max_function_calls, submit_tool=self.SUBMIT_TOOL.get(name))
            agent = self._build_agent(client_factory, name, role, guard, default_options)
            self.agents[name] = agent
            self._connect(name, role, agent)
            self.guards[name] = guard
            self.locks[name] = asyncio.Lock()

    def _build_agent(self, client_factory: ClientFactory, name: str, role: Role, guard: ToolGuard,
                     default_options: dict[str, Any] | None) -> Agent:
        """The role's agent: its own instructions, and only its own tools."""
        ctx = self.ctx
        return Agent(
            client_factory(role),
            name=name,
            instructions=instructions(name, ctx.data.missing_tools()),
            tools=data_tools(ctx, name, set(role.data)) + state_tools(ctx, name, set(role.state)),
            middleware=[guard, UsageTracker(ctx, name)],
            default_options=dict(default_options or {}),
        )

    def _connect(self, name: str, role: Role, agent: Agent) -> None:
        """Make the agent reachable. In process there is nothing to do."""

    async def _reject(self, agent_name: str, reason: str) -> None:
        self.ctx.bus.emit(EventType.A2A_REJECTED, agent=agent_name, reason=reason)

    async def _send(self, name: str, intent: Intent) -> tuple[str, str, str]:
        """Run one intent on the agent; returns (task state, status detail, the agent's text)."""
        try:
            message = render_intent(parse_intent(dump_intent(intent)))
        except IntentError as exc:
            await self._reject(name, str(exc))
            return REJECTED, str(exc), ""
        agent = self.agents[name]
        try:
            response = await agent.run(message, session=agent.create_session())
        except Exception as exc:  # as the A2A executor does: the task fails with the error's text (and its type)
            return FAILED, f"{type(exc).__name__}: {exc}", ""
        return COMPLETED, "", response.text

    async def ask(self, intent: Intent, task_id: str) -> tuple[Any, str]:
        """Send an intent and return (what the agent submitted, its final text)."""
        name = intent.recipient
        submit_tool = self.SUBMIT_TOOL.get(name)
        async with self.locks[name]:
            self.ctx.current_task[name] = task_id
            if isinstance(intent, RequestEvidence):
                self.guards[name].task_budget[task_id] = intent.budget.tool_calls
            self.ctx.bus.emit(EventType.A2A_MESSAGE, agent=intent.sender, direction="request", to=name,
                              task_id=task_id, intent=intent_json(intent))
            self.ctx.bus.emit(EventType.AGENT_ACTIVATED, agent=name, task_id=task_id)
            token = current_agent.set(name)
            try:
                text = await self._run_with_retry(intent, name, task_id)
                if task_id not in self.ctx.submissions and submit_tool and hasattr(intent, "question"):
                    # One nudge: the work done so far is in the shared state, so a fresh request can finish it.
                    self.ctx.bus.emit(EventType.AGENT_FAILED, agent=name, task_id=task_id, attempt=0,
                                      error=f"ended without {submit_tool}; nudging once: {text[:200]}")
                    self.guards[name].all_calls[task_id] = 0
                    nudge = intent.model_copy(update={"question": (
                        f"Your previous attempt at this task ended before you called {submit_tool}. Your "
                        f"recorded work is in view_state. Do at most two more calls if essential, then call "
                        f"{submit_tool}. Original request: {intent.question}")})
                    text = await self._run_with_retry(nudge, name, task_id)
            finally:
                current_agent.reset(token)
            return self.ctx.submissions.get(task_id), text

    async def _run_with_retry(self, intent: Intent, name: str, task_id: str) -> str:
        for attempt in (1, 2):
            try:
                state, detail, text = await asyncio.wait_for(self._send(name, intent), timeout=self.timeout)
                if state == FAILED:
                    raise _TaskFailed(detail or "agent task failed")
                if state == REJECTED:
                    return f"REJECTED: {detail}"
                return text
            except Exception as exc:  # any agent-side failure: model error, timeout, protocol error
                self.ctx.bus.emit(EventType.AGENT_FAILED, agent=name, task_id=task_id, attempt=attempt,
                                  error=f"{type(exc).__name__}: {exc}"[:400])
                if attempt == 2:
                    raise AgentFailure(f"{name} failed twice on {task_id}: {type(exc).__name__}") from exc
        raise AssertionError("unreachable")

    async def aclose(self) -> None:
        """Release transport resources. In process there are none."""
