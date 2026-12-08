"""The single-agent baseline: one MAF agent with the same data tools, state tools, evidence gate,
confidence function, report tool and budgets as the multi-agent system. It has no orchestrator,
no specialists, no reconciler, no critic and no A2A messaging, so a comparison isolates collaboration.
"""

from agent_framework import Agent

from incident_investigator.application.agents.roster import (
    CHANGE_DATA,
    OBSERVABILITY_DATA,
    Role,
)
from incident_investigator.application.agents.runtime import ClientFactory
from incident_investigator.application.middleware import ToolGuard, UsageTracker
from incident_investigator.application.render import to_slack
from incident_investigator.application.report_builder import build_report
from incident_investigator.application.run_context import RunContext, current_agent
from incident_investigator.application.tools import data_tools, state_tools
from incident_investigator.domain.events import EventType
from incident_investigator.domain.evidence import Evidence, SourceKind
from incident_investigator.domain.graph import Phase, Task, TaskStatus
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.llm.client import request_options

NAME = "single-agent"
ROLE = Role(NAME, "Investigates the incident alone, end to end.", OBSERVABILITY_DATA | CHANGE_DATA,
            frozenset({"view_state", "read_evidence", "record_fact", "record_inference", "record_assumption",
                       "flag_contradiction", "resolve_contradiction", "add_open_question", "propose_hypothesis",
                       "label_evidence", "set_hypothesis_status", "submit_report"}), 120)


def _instructions(*extra: str, unavailable: frozenset[str] = frozenset()) -> str:
    from incident_investigator.application.agents.roster import prompt
    return "\n".join(prompt(name, unavailable) for name in ("_common", "single_agent", *extra))


async def run_single_agent(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    return await run_investigator(ctx, client_factory, slack, extra_prompt=("self_verify",))


async def run_investigator(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None, *,
                           name: str = NAME, extra_tools: list | None = None, extra_prompt: tuple[str, ...] = (),
                           self_approves: bool = True, extra_middleware: list | None = None) -> Report:
    """One agent holding the whole investigation. The baseline uses it as is; the hybrid adds delegation and
    verification tools and lets only the verifier approve (`self_approves=False`)."""
    state, bus = ctx.state, ctx.bus
    inc = state.incident
    bus.emit(EventType.RUN_STARTED, agent=name, incident=inc.model_dump(mode="json"), mode=str(inc.mode),
             system=ctx.system, caps=state.caps.model_dump())
    lines = [f"{a.name} on {a.service} fired {a.fired_at.isoformat()}: {a.summary}" for a in inc.alerts]
    lines += [f"report: {r}" for r in inc.reports] + ([f"error signature: {inc.error_signature}"] if inc.error_signature else [])
    lines.append(f"impact started {inc.impact_started_at.isoformat()}")
    state.ledger.register_evidence(Evidence.build(kind=SourceKind.ALERT, source="intake/incident", connector="intake",
                                                  query={"incident": inc.id}, summary="\n".join(lines),
                                                  records=[inc.model_dump(mode="json")]))
    if slack:
        await slack.post(f"Investigating {inc.id} ({inc.severity}): {inc.title}.")

    state.round = state.usage.rounds = 1
    state.phase = Phase.EXECUTE
    bus.emit(EventType.PHASE_CHANGED, agent=name, phase=str(state.phase), round=1)
    task = state.tasks.add(Task(id=state.tasks.new_id(1, name), agent=name, round=1, purpose="investigate"))
    ctx.current_task[name] = task.id
    guard = ToolGuard(ctx, name, max_calls=ROLE.max_function_calls, submit_tool="submit_report")
    agent = Agent(client_factory(ROLE), name=name, instructions=_instructions(*extra_prompt, unavailable=ctx.data.missing_tools()),
                  tools=data_tools(ctx, name, set(ROLE.data)) + state_tools(ctx, name, set(ROLE.state))
                  + list(extra_tools or []),
                  middleware=[guard, UsageTracker(ctx, name), *(extra_middleware or [])],
                  default_options=request_options(ctx.settings))
    prompt = (f"Investigate incident {inc.id}: {inc.title}. {inc.description} "
              f"Mode: {inc.mode}. Use view_state to start.")
    bus.emit(EventType.AGENT_ACTIVATED, agent=name, task_id=task.id)
    token = current_agent.set(name)
    reason = "agent finished"
    try:
        await agent.run(prompt)
        if task.id not in ctx.submissions:
            guard.all_calls[task.id] = 0
            await agent.run(f"You ended without calling submit_report. Read view_state, then call submit_report "
                            f"for {inc.id} now.")
    except Exception as exc:  # recovery: the report is still built from the shared state
        state.failures.append({"what": name, "error": f"{type(exc).__name__}: {exc}"[:300]})
        reason = f"error: {type(exc).__name__}"
    finally:
        current_agent.reset(token)
    narrative = ctx.submissions.get(task.id)
    state.tasks.update(task.id, TaskStatus.DONE if narrative else TaskStatus.FAILED)
    if not narrative:
        state.failures.append({"what": name, "error": "finished without submitting a report"})
    if self_approves and isinstance(narrative, dict) and narrative.get("verdict") == "conclusive":
        state.critic_approved = True  # the agent's own judgement stands in for review; computed checks still gate it
    ctx.tick_wall()
    if (spent := state.usage.exceeded(state.caps)):
        reason = f"budget: {spent}"
    state.phase = Phase.REPORT
    bus.emit(EventType.PHASE_CHANGED, agent=name, phase="report", round=1)
    report = build_report(state, system=ctx.system, narrative=narrative if isinstance(narrative, dict) else None,
                          termination_reason=reason)
    bus.emit(EventType.RUN_TERMINATED, agent=name, reason=reason, verdict=str(report.verdict),
             usage=state.usage.model_dump())
    bus.emit(EventType.REPORT_READY, agent=name, report=report.model_dump(mode="json"))
    if slack:
        await slack.post(to_slack(report))
        bus.emit(EventType.SLACK_POSTED, agent=name, text=to_slack(report), final=True)
    return report
