"""The forked team (experimental): the multi-agent system, with every role started as a fork of one shared history.

The multi-agent team loses information at every handoff: each role starts in a fresh session from a short brief
(the request and a view of the shared state), so nothing another role saw or reasoned reaches it except what was
written down. This system keeps the team and its control loop exactly as they are (the same orchestrator code,
rounds, roles, parallel dispatch, budgets, critic and stop rules) and changes only how a role starts.

    trunk    one conversation holds the whole investigation: every role's request, its tool calls with their
             full results, and its answer, in the order the orchestrator asked for them.
    fork     when the orchestrator asks a role for something, the trunk is copied and the copy assumes the role:
             one user message names the role, carries the role's own instructions and the request. Everything
             before that message is the team's shared history; the fork sees all of it.
    merge    when the fork finishes, its role message and everything it did are appended to the trunk, so the
             next fork, whatever its role, inherits them. Requests dispatched in parallel form a group: every
             attempt in the group (a retry, or the nudge to submit) starts from the trunk as it was when the group
             began, plus that task's own earlier attempts, never a parallel peer's work. The group's turns are
             appended in the order the requests were made, once the last of them has finished.
    roles    every fork has the same system prompt (the team's common method) and the same tools (the union of
             all roles' tools), so all forks share one prompt prefix and the provider's prompt cache. A role's
             own tool limits are enforced by middleware: a call to another role's tool is refused, not run.

The critic is a fork like every other role, so it reads the team's reasoning before judging it. The multi-agent
system keeps its critic independent; the comparison shows what that costs or buys.

It runs in process: the A2A transport the multi-agent team uses carries one message per request, not a
conversation. The transport does not change what the model receives (tests/fixtures/parity.json).
"""

from collections.abc import Awaitable, Callable
from typing import Any

from agent_framework import Agent, Content, FunctionInvocationContext, FunctionMiddleware, Message

from incident_investigator.application.agents.roster import Role, prompt
from incident_investigator.application.agents.runtime import (
    COMPLETED,
    FAILED,
    REJECTED,
    AgentRuntime,
    ClientFactory,
)
from incident_investigator.application.intent import Intent, IntentError, dump_intent, parse_intent, render_intent
from incident_investigator.application.middleware import ToolGuard, UsageTracker
from incident_investigator.application.run_context import RunContext
from incident_investigator.application.tools import data_tools, state_tools
from incident_investigator.domain.events import EventType
from incident_investigator.domain.report import Report
from incident_investigator.experiments.orchestrator import Orchestrator
from incident_investigator.experiments.roster import ROLES, SUBMIT_TOOL
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.llm.client import request_options

NAME = "team-fork"
MARK = "[Fork]"
TEAM = ("You work in an incident-investigation team that shares one conversation. Each turn of the team starts with "
        f"a {MARK} message: the conversation up to there was copied, and the copy took on the role that message "
        "names, with that role's instructions and request. Earlier turns are other roles' work, including their tool "
        "calls and full results. Act only as the role your "
        "latest " + MARK + " message gives you.\n\n")

ALL_DATA = frozenset().union(*(r.data for r in ROLES.values()))
ALL_STATE = frozenset().union(*(r.state for r in ROLES.values()))


def fork_message(name: str, role: Role, request: str, unavailable: frozenset[str] = frozenset()) -> str:
    return (f"{MARK} From here you are the {name}: {role.description} Only the {name}'s tools will run; any other "
            f"tool call is refused.\n\nThe {name}'s instructions:\n{prompt(name, unavailable)}\n\nYour request:\n"
            f"{request}")


class RoleScope(FunctionMiddleware):
    """Every fork is offered every role's tools (one shared prompt prefix); only its own role's tools run."""

    def __init__(self, ctx: RunContext, role: str, allowed: set[str]) -> None:
        self.ctx, self.role, self.allowed = ctx, role, allowed

    async def process(self, context: FunctionInvocationContext, call_next: Callable[[], Awaitable[None]]) -> None:
        if context.function.name not in self.allowed:
            self.ctx.bus.emit(EventType.TOOL_REFUSED, agent=self.role, tool=context.function.name,
                              reason="not this role's tool")
            context.result = (f"Not run: {context.function.name} is not one of the {self.role}'s tools. Yours are: "
                              f"{', '.join(sorted(self.allowed))}.")
            return
        await call_next()


def _names(tools: list) -> set[str]:
    return {getattr(t, "__name__", None) or getattr(t, "name") for t in tools}


class TeamForkRuntime(AgentRuntime):
    """The multi-agent team's roles, each run as a fork of the trunk."""

    ROLES = ROLES
    SUBMIT_TOOL = SUBMIT_TOOL

    def __init__(self, ctx: RunContext, client_factory: ClientFactory, roles=None, **kwargs: Any) -> None:
        self.trunk: list[Message] = []
        self._base: list[Message] = []  # the trunk when the current group of requests began
        self._group: dict[str, tuple[int, list[Message]]] = {}  # task id -> (request order, its turns so far)
        self._started = 0
        self._inflight = 0
        super().__init__(ctx, client_factory, roles, **kwargs)

    def _build_agent(self, client_factory: ClientFactory, name: str, role: Role, guard: ToolGuard,
                     default_options: dict[str, Any] | None) -> Agent:
        ctx = self.ctx
        unavailable = ctx.data.missing_tools()
        own = _names(data_tools(ctx, name, set(role.data)) + state_tools(ctx, name, set(role.state)))
        return Agent(
            client_factory(role),
            name=name,
            instructions=TEAM + prompt("_common", unavailable),
            tools=data_tools(ctx, name, set(ALL_DATA)) + state_tools(ctx, name, set(ALL_STATE)),
            middleware=[RoleScope(ctx, name, own), guard, UsageTracker(ctx, name)],
            default_options=dict(default_options or {}),
        )

    async def ask(self, intent: Intent, task_id: str) -> tuple[Any, str]:
        """One request, with its retries and nudge, as a member of the current group (see the module docstring)."""
        if self._inflight == 0:
            self._base = list(self.trunk)
        self._group[task_id] = (self._started, [])
        self._started += 1
        self._inflight += 1
        try:
            return await super().ask(intent, task_id)
        finally:
            self._inflight -= 1
            if self._inflight == 0:
                for _, turns in sorted(self._group.values(), key=lambda g: g[0]):
                    self.trunk.extend(turns)
                self._group.clear()

    async def _send(self, name: str, intent: Intent) -> tuple[str, str, str]:
        try:
            request = render_intent(parse_intent(dump_intent(intent)))
        except IntentError as exc:
            await self._reject(name, str(exc))
            return REJECTED, str(exc), ""
        task_id = self.ctx.current_task[name]
        _, own = self._group[task_id]
        turn = Message(role="user", contents=[Content.from_text(
            fork_message(name, self.ROLES[name], request, self.ctx.data.missing_tools()))])
        agent = self.agents[name]
        try:
            response = await agent.run([*self._base, *own, turn], session=agent.create_session())
        except Exception as exc:  # as the other runtimes: the task fails with the error's text; nothing is merged
            return FAILED, f"{type(exc).__name__}: {exc}", ""
        own.extend([turn, *response.messages])
        return COMPLETED, "", response.text


async def run_team_fork(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    runtime = TeamForkRuntime(ctx, client_factory, default_options=request_options(ctx.settings))
    try:
        return await Orchestrator(ctx, runtime, slack=slack, checkpoint=ctx.checkpoint,
                                  resume_from=ctx.resume_from).run()
    finally:
        await runtime.aclose()
