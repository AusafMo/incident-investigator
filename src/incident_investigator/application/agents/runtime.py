"""Builds every role as a MAF agent served over A2A, and sends typed intents to them.

One task per agent at a time (a lock per agent), so "the task an agent is working on" is always
well defined for its tools. A failed agent call is retried once; a second failure is raised to the
orchestrator, which records it and carries on.
"""

import asyncio
from collections.abc import Callable, Iterable
from typing import Any

from agent_framework import Agent

from incident_investigator.application.a2a_host import (
    AgentEndpoint,
    build_agent_app,
    build_agent_card,
    connect_in_process,
    intent_json,
    intent_message,
    task_outcome,
)
from incident_investigator.application.agents.roster import ROLES, SUBMIT_TOOL, Role, instructions
from incident_investigator.application.intent import Intent, RequestEvidence
from incident_investigator.application.middleware import ToolGuard, UsageTracker
from incident_investigator.application.run_context import RunContext, current_agent
from incident_investigator.application.tools import data_tools, state_tools
from incident_investigator.domain.events import EventType

ClientFactory = Callable[[Role], Any]


class AgentFailure(RuntimeError):
    """An agent failed twice on the same task."""


class _TaskFailed(RuntimeError):
    pass


class AgentRuntime:
    def __init__(self, ctx: RunContext, client_factory: ClientFactory, roles: Iterable[str] = tuple(ROLES), *,
                 timeout: float = 300.0, default_options: dict[str, Any] | None = None) -> None:
        self.ctx = ctx
        self.timeout = timeout
        self.endpoints: dict[str, AgentEndpoint] = {}
        self.guards: dict[str, ToolGuard] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        for name in roles:
            role = ROLES[name]
            guard = ToolGuard(ctx, name, max_calls=role.max_function_calls, submit_tool=SUBMIT_TOOL.get(name))
            agent = Agent(
                client_factory(role),
                name=name,
                instructions=instructions(name, ctx.data.missing_tools()),
                tools=data_tools(ctx, name, set(role.data)) + state_tools(ctx, name, set(role.state)),
                middleware=[guard, UsageTracker(ctx, name)],
                default_options=dict(default_options or {}),
            )
            card = build_agent_card(name, role.description)

            async def on_reject(agent_name: str, reason: str) -> None:
                ctx.bus.emit(EventType.A2A_REJECTED, agent=agent_name, reason=reason)

            self.endpoints[name] = connect_in_process(card, build_agent_app(agent, card, on_reject=on_reject),
                                                      timeout=timeout)
            self.guards[name] = guard
            self.locks[name] = asyncio.Lock()

    async def ask(self, intent: Intent, task_id: str) -> tuple[Any, str]:
        """Send an intent and return (what the agent submitted, its final text)."""
        name = intent.recipient
        endpoint = self.endpoints[name]
        async with self.locks[name]:
            self.ctx.current_task[name] = task_id
            if isinstance(intent, RequestEvidence):
                self.guards[name].task_budget[task_id] = intent.budget.tool_calls
            self.ctx.bus.emit(EventType.A2A_MESSAGE, agent=intent.sender, direction="request", to=name,
                              task_id=task_id, intent=intent_json(intent))
            self.ctx.bus.emit(EventType.AGENT_ACTIVATED, agent=name, task_id=task_id)
            token = current_agent.set(name)
            try:
                text = await self._run_with_retry(endpoint, intent, name, task_id)
                if task_id not in self.ctx.submissions and SUBMIT_TOOL.get(name) and hasattr(intent, "question"):
                    # One nudge: the work done so far is in the shared state, so a fresh request can finish it.
                    self.ctx.bus.emit(EventType.AGENT_FAILED, agent=name, task_id=task_id, attempt=0,
                                      error=f"ended without {SUBMIT_TOOL[name]}; nudging once: {text[:200]}")
                    self.guards[name].all_calls[task_id] = 0
                    nudge = intent.model_copy(update={"question": (
                        f"Your previous attempt at this task ended before you called {SUBMIT_TOOL[name]}. Your "
                        f"recorded work is in view_state. Do at most two more calls if essential, then call "
                        f"{SUBMIT_TOOL[name]}. Original request: {intent.question}")})
                    text = await self._run_with_retry(endpoint, nudge, name, task_id)
            finally:
                current_agent.reset(token)
            return self.ctx.submissions.get(task_id), text

    async def _run_with_retry(self, endpoint: AgentEndpoint, intent: Intent, name: str, task_id: str) -> str:
        for attempt in (1, 2):
            try:
                response = await asyncio.wait_for(endpoint.client.run(intent_message(intent)), timeout=self.timeout)
                state, detail = task_outcome(response)
                if state == "TASK_STATE_FAILED":
                    raise _TaskFailed(detail or "agent task failed")
                if state == "TASK_STATE_REJECTED":
                    return f"REJECTED: {detail}"
                return response.text
            except Exception as exc:  # any agent-side failure: model error, timeout, protocol error
                self.ctx.bus.emit(EventType.AGENT_FAILED, agent=name, task_id=task_id, attempt=attempt,
                                  error=f"{type(exc).__name__}: {exc}"[:400])
                if attempt == 2:
                    raise AgentFailure(f"{name} failed twice on {task_id}: {type(exc).__name__}") from exc
        raise AssertionError("unreachable")

    async def aclose(self) -> None:
        for endpoint in self.endpoints.values():
            await endpoint.aclose()
