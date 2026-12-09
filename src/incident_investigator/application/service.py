"""Composition root for one investigation: world or live sources, data plane, agents, Slack, run log."""

import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from incident_investigator.application.agents.runtime import ClientFactory
from incident_investigator.application.feedback import check_writable_kb
from incident_investigator.application.render import to_markdown
from incident_investigator.application.run_context import EventBus, RunContext
from incident_investigator.application.systems import runner_for
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.domain.graph import InvestigationState
from incident_investigator.domain.incident import Incident
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.catalog import Catalog
from incident_investigator.infrastructure.connectors.live import build_live_data_plane, simulated_mcp_configs
from incident_investigator.infrastructure.connectors.registry import build_data_plane
from incident_investigator.infrastructure.delivery import report_route
from incident_investigator.infrastructure.knowledge.base import KnowledgeBase
from incident_investigator.infrastructure.knowledge.store import JsonStore
from incident_investigator.infrastructure.llm.client import build_chat_client
from incident_investigator.infrastructure.run_store import RunStore
from incident_investigator.simulation.local_server import serve_locally
from incident_investigator.simulation.upstreams import asgi_transports, build_upstreams, repo_map
from incident_investigator.simulation.world import World

def controls() -> dict:
    """The code version a run used, for the evaluation record."""
    import subprocess

    def git(*args: str) -> str:
        try:
            return subprocess.run(["git", *args], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return {"git_sha": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain", "--untracked-files=no"))}


# Bound to a run context; returns the report. Every system's runner fits (application.systems.runner_for).
SystemRunner = Callable[[RunContext, ClientFactory, SlackNotifier | None], Any]


@dataclass
class RunResult:
    run_id: str
    run_dir: Path
    report: Report
    ctx: RunContext


def default_client_factory(settings: Settings) -> ClientFactory:
    def make(role):
        client, _ = build_chat_client(settings, max_function_calls=role.max_function_calls,
                                      max_seconds=settings.agent_max_seconds)
        return client
    return make


async def investigate(
    scenario_dir: Path,
    settings: Settings,
    *,
    system: str = "single-verified",
    runner: SystemRunner | None = None,
    client_factory: ClientFactory | None = None,
    caps: BudgetCaps | None = None,
    run_id: str | None = None,
    bus: EventBus | None = None,
    connector_timeout: float = 2.0,
    knowledge: str = "auto",
    resume: bool = False,
    worker: str | None = None,
    meta_extra: dict | None = None,
) -> RunResult:
    runner = runner or runner_for(system)
    world = World.load(scenario_dir)
    if settings.kb_dir is not None and knowledge == "auto":
        check_writable_kb(settings.kb_dir, settings)  # never seed or write a KB inside data/ or a run's seeded copy
    run_id = run_id or f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{world.incident.id}-{system}"
    if settings.llm_cache_per_run:
        settings = settings.model_copy(update={"llm_cache_dir": settings.llm_cache_dir / run_id})
    store_out = RunStore(settings.runs_dir, run_id)
    checkpoint = store_out.load_checkpoint() if resume else None
    bus = bus or EventBus(run_id)
    bus.run_id = run_id
    if checkpoint is not None:
        bus.start_seq = store_out.event_count()
    bus.sinks.append(store_out.write_event)
    route = report_route(settings)
    if checkpoint is None:
        store_out.write_json("meta.json", {"run_id": run_id, "incident_id": world.incident.id, "system": system,
                                   "scenario": scenario_dir.name, "title": world.incident.title,
                                   "started_at": datetime.now(UTC).isoformat(), "llm_mode": settings.llm_mode,
                                   "model": settings.llm_model, "llm_thinking": settings.llm_thinking,
                                   "llm_reasoning_effort": settings.llm_reasoning_effort or "provider default",
                                   "caps": (caps or BudgetCaps()).model_dump(), "report_mode": route.mode,
                                   "slack_real": route.token is not None, "web_search": settings.web_search_enabled,
                                   "kb_persistent": settings.kb_dir is not None and knowledge == "auto",
                                   "llm_cache_per_run": settings.llm_cache_per_run,
                                   **controls(), **(meta_extra or {})})

    upstreams = build_upstreams(world, timeout_delay=connector_timeout + 0.5)

    # Knowledge base: persistent when KB_DIR is set (and not in evaluation), otherwise a read-only copy per run.
    persistent = settings.kb_dir is not None and knowledge == "auto"
    store = JsonStore(settings.kb_dir if persistent else store_dir_for(settings, run_id))
    kb = KnowledgeBase(store)
    await kb.sync_from_world(world)
    store.read_only = not persistent

    async def on_event(kind: str, payload: dict) -> None:
        bus.emit(kind, **payload)

    mcp_url = (settings.firecrawl_mcp_url.format(api_key=settings.firecrawl_api_key.get_secret_value())
               if settings.web_search_enabled else None)
    plane = build_data_plane(base_urls=upstreams.base_urls, repos=repo_map(world), transports=asgi_transports(upstreams),
                             timeout=connector_timeout, web_mcp_url=mcp_url, web_searches=settings.web_searches_per_run,
                             mode=settings.llm_mode, store_dir=settings.llm_cache_dir / "web", on_event=on_event,
                             kb=kb, **(simulated_mcp_configs(world, settings) if settings.simulated_via_mcp else {}))
    await plane.open()
    if checkpoint is not None:
        state = InvestigationState.from_snapshot(world.incident, checkpoint["state"])
    else:
        state = InvestigationState(world.incident, caps)
        state.known_services = {svc.name for svc in world.context.services}
    ctx = RunContext(run_id=run_id, system=system, state=state, data=plane, bus=bus, settings=settings)
    ctx.checkpoint = store_out.save_checkpoint
    ctx.resume_from = ({**checkpoint, "worker": worker} if checkpoint is not None else None)
    if checkpoint is not None:  # wall time continues from where the previous worker stopped
        ctx.started -= state.usage.wall_seconds
    client_factory = client_factory or default_client_factory(settings)

    async with contextlib.AsyncExitStack() as stack:
        if route.real:  # on-call channel, or the review channel in shadow mode
            slack = SlackNotifier(token=route.token, channel=route.channel)
        else:
            url = await stack.enter_async_context(serve_locally(upstreams.apps["slack"]))
            slack = SlackNotifier(token="xoxb-synthetic", channel=route.channel, base_url=f"{url}/api/")
        try:
            report = await runner(ctx, client_factory, slack)
        finally:
            await plane.aclose()

    if persistent:
        await kb.record_run(report, run_id=run_id, system=system, critic_approved=state.critic_approved,
                            services=world.incident.affected_services, title=world.incident.title)
    store_out.write_json("report.json", report.model_dump(mode="json"))
    store_out.write_text("report.md", to_markdown(report) + _fix_section(settings, store_out, report, state,
                                                                          world.incident.impact_started_at, bus))
    store_out.write_json("state.json", state.snapshot())
    store_out.write_json("slack.json", upstreams.slack.messages)
    store_out.write_json("faults.json", upstreams.injector.log)
    store_out.close()
    bus.close()
    return RunResult(run_id=run_id, run_dir=store_out.dir, report=report, ctx=ctx)


def _fix_section(settings: Settings, store_out, report: Report, state, impact_started_at, bus) -> str:
    """The fix-PR dry run (D-56): plan and patch in the run folder, and a section for report.md."""
    if settings.fix_prs == "off":
        return ""
    from incident_investigator.application.fix.dry_run import plan_and_write

    try:
        _, section = plan_and_write(store_out, report, state.ledger.evidence, impact_started_at, bus.events)
    except Exception as exc:  # the dry run must never cost a finished investigation its files
        store_out.write_json("fix.json", {"mode": "dry-run", "pr": False, "error": f"{type(exc).__name__}: {exc}"})
        return f"\n## Proposed fix (dry run)\n\nNo fix PR: the fix planner failed ({type(exc).__name__}).\n"
    return section


def store_dir_for(settings: Settings, run_id: str):
    return settings.runs_dir / run_id / "kb"


def load_catalog(settings: Settings) -> Catalog:
    return Catalog.load(settings.services_file) if settings.services_file else Catalog()


async def investigate_live(
    incident: Incident,
    settings: Settings,
    *,
    system: str = "single-verified",
    runner: SystemRunner | None = None,
    client_factory: ClientFactory | None = None,
    caps: BudgetCaps | None = None,
    run_id: str | None = None,
    bus: EventBus | None = None,
    catalog: Catalog | None = None,
    meta_extra: dict | None = None,
    plane_factory: Callable[..., Any] | None = None,
) -> RunResult:
    """Investigate an incident against real systems (DATA_PLANE=live): only configured sources, each read-only,
    and each credential checked for write power before its tools are offered (docs/CONNECTORS.md)."""
    from incident_investigator.infrastructure.connectors.credentials import enforce_read_only

    runner = runner or runner_for(system)
    catalog = catalog if catalog is not None else load_catalog(settings)
    run_id = run_id or f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{incident.id}-{system}"
    store_out = RunStore(settings.runs_dir, run_id)
    bus = bus or EventBus(run_id)
    bus.run_id = run_id
    bus.sinks.append(store_out.write_event)
    store_out.write_json("meta.json", {"run_id": run_id, "incident_id": incident.id, "system": system,
                                       "scenario": None, "data_plane": "live", "title": incident.title,
                                       "started_at": datetime.now(UTC).isoformat(), "llm_mode": settings.llm_mode,
                                       "model": settings.llm_model, "caps": (caps or BudgetCaps()).model_dump(),
                                       **controls(), **(meta_extra or {})})
    persistent = settings.kb_dir is not None
    store = JsonStore(settings.kb_dir if persistent else store_dir_for(settings, run_id))
    kb = KnowledgeBase(store)
    await kb.sync_from_catalog(catalog)

    async def on_event(kind: str, payload: dict) -> None:
        bus.emit(kind, **payload)

    plane = (plane_factory or build_live_data_plane)(settings, catalog=catalog, kb=kb,
                                                     work_dir=store_out.dir / "connectors", on_event=on_event)
    await plane.open()
    checks = await enforce_read_only(plane, settings, catalog)
    store_out.write_json("sources.json", {"tools": sorted(plane.data_tools()),
                                          "checks": [c.model_dump() for c in checks]})
    state = InvestigationState(incident, caps)
    state.known_services = {s.name for s in catalog.services} | set(incident.affected_services)
    ctx = RunContext(run_id=run_id, system=system, state=state, data=plane, bus=bus, settings=settings)
    ctx.checkpoint = store_out.save_checkpoint
    client_factory = client_factory or default_client_factory(settings)
    slack = (SlackNotifier(token=settings.slack_bot_token.get_secret_value(), channel=settings.slack_channel_id)
             if settings.slack_bot_token and settings.slack_channel_id else None)
    try:
        report = await runner(ctx, client_factory, slack)
    finally:
        await plane.aclose()
    if persistent:
        await kb.record_run(report, run_id=run_id, system=system, critic_approved=state.critic_approved,
                            services=incident.affected_services, title=incident.title)
    store_out.write_json("report.json", report.model_dump(mode="json"))
    store_out.write_text("report.md", to_markdown(report) + _fix_section(settings, store_out, report, state,
                                                                          incident.impact_started_at, bus))
    store_out.write_json("state.json", state.snapshot())
    store_out.close()
    bus.close()
    return RunResult(run_id=run_id, run_dir=store_out.dir, report=report, ctx=ctx)
