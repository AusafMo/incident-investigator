"""Builds a run context over the test world with scripted agents, for application-layer tests."""

import re

from incident_investigator.application.run_context import EventBus, RunContext
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.domain.graph import InvestigationState
from incident_investigator.infrastructure.connectors.registry import build_data_plane
from incident_investigator.infrastructure.llm.client import function_invocation_config
from incident_investigator.infrastructure.llm.scripted import ScriptedChatClient, last_tool_result, say
from incident_investigator.simulation.upstreams import asgi_transports, build_upstreams, repo_map
from incident_investigator.simulation.world import World
from tests.worlds import write_world

EV = re.compile(r"ev:[a-z]+-[0-9a-f]{8}")


def offline_settings(tmp_path) -> Settings:
    return Settings(_env_file=None, llm_api_key=None, llm_mode="live", runs_dir=tmp_path / "runs",
                    llm_cache_dir=tmp_path / "cache", firecrawl_api_key=None)


async def make_ctx(tmp_path, faults=None, caps: BudgetCaps | None = None) -> RunContext:
    world = World.load(write_world(tmp_path, faults))
    up = build_upstreams(world, timeout_delay=0.2)
    bus = EventBus("run-test")

    async def on_event(kind, payload):
        bus.emit(kind, **payload)

    plane = build_data_plane(base_urls=up.base_urls, repos=repo_map(world), transports=asgi_transports(up),
                             timeout=0.05, store_dir=tmp_path / "store", on_event=on_event)
    return RunContext(run_id="run-test", system="multi-agent", state=InvestigationState(world.incident, caps),
                      data=plane, bus=bus, settings=offline_settings(tmp_path))


def first_evidence_id(messages) -> str | None:
    for m in messages:
        for c in m.contents:
            if c.type == "function_result":
                found = EV.search(str(c.result))
                if found:
                    return found.group(0)
    return None


def scripted(*steps):
    """A responder that plays `steps` in order, one per completed tool call. Each step gets the history."""
    def respond(messages):
        done = sum(1 for m in messages for c in m.contents if c.type == "function_result")
        return steps[done](messages) if done < len(steps) else say("done")
    return respond


def scripted_client(responder):
    return ScriptedChatClient(responder, function_invocation_configuration=function_invocation_config())


__all__ = ["make_ctx", "scripted", "scripted_client", "first_evidence_id", "last_tool_result", "offline_settings"]
