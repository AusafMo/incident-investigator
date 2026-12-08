"""P0 spike: a parallel two-agent A2A run, recorded once, replays byte-identically with no model calls."""

import asyncio

from agent_framework import Agent

from incident_investigator.experiments.a2a_host import build_agent_app, build_agent_card, connect_in_process, intent_message
from incident_investigator.application.intent import Budget, RequestEvidence
from incident_investigator.infrastructure.llm.replay import RecordReplayMiddleware
from incident_investigator.infrastructure.llm.scripted import ScriptedChatClient, call, last_tool_result, say


def metrics(service: str) -> str:
    """Query a metric for a service."""
    return f"{service} p99 8ms [ev:met-0072]"


def deploys(service: str) -> str:
    """List deploys for a service."""
    return f"{service} v2.14.0 [ev:dep-0031]"


def make_responder(tool: str):
    def respond(messages):
        result = last_tool_result(messages)
        return say(f"INFORM {result}") if result else call(tool, service="payments-api")
    return respond


def never(messages):
    raise AssertionError("model called during replay")


def request(recipient: str) -> RequestEvidence:
    return RequestEvidence(
        sender="orchestrator", recipient=recipient, incident_id="INC-1", question=f"What does {recipient} show?",
        discriminates=["H1"], expected_output="one line with evidence ids", done_criteria="cited or NO_DATA",
        budget=Budget(tool_calls=3, seconds=30),
    )


async def run_pair(store, mode, responders):
    endpoints, mws = [], []
    for name, tool in (("observability", metrics), ("change", deploys)):
        mw = RecordReplayMiddleware(store, mode, "test-model")
        agent = Agent(ScriptedChatClient(responders[name], middleware=[mw]), name=name, tools=[tool])
        card = build_agent_card(name, f"{name} agent")
        endpoints.append(connect_in_process(card, build_agent_app(agent, card)))
        mws.append(mw)
    try:
        results = await asyncio.gather(*(e.client.run(intent_message(request(e.card.name))) for e in endpoints))
    finally:
        for e in endpoints:
            await e.aclose()
    return [r.text for r in results], mws


async def test_parallel_run_replays_without_model_calls(tmp_path):
    recorded, rec_mws = await run_pair(tmp_path, "record", {"observability": make_responder("metrics"),
                                                            "change": make_responder("deploys")})
    replayed, rep_mws = await run_pair(tmp_path, "replay", {"observability": never, "change": never})

    assert replayed == recorded
    assert sum(m.recorded for m in rec_mws) == 4
    assert sum(m.hits for m in rep_mws) == 4
