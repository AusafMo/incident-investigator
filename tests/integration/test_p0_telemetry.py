"""P0 spike: MAF agent and tool spans land in a local JSONL file with GenAI attributes."""

from agent_framework import Agent
from opentelemetry import trace

from incident_investigator.infrastructure.llm.scripted import ScriptedChatClient, call, last_tool_result, say
from incident_investigator.infrastructure.telemetry import read_spans, setup_tracing


def deploys(service: str) -> str:
    """List recent deploys for a service."""
    return f"{service}: v2.14.0 rolled out 10:01"


def responder(messages):
    return say("done") if last_tool_result(messages) else call("deploys", service="payments-api")


async def test_agent_and_tool_spans_are_exported(tmp_path):
    trace_file = setup_tracing(tmp_path / "traces.jsonl")
    agent = Agent(ScriptedChatClient(responder), name="change", tools=[deploys])
    await agent.run("what changed?")
    trace.get_tracer_provider().force_flush()

    spans = read_spans(trace_file)
    names = [s["name"] for s in spans]
    attrs = [s.get("attributes", {}) for s in spans]
    assert any(n.startswith("invoke_agent") for n in names), names
    assert any(n.startswith("execute_tool") for n in names), names
    assert any(a.get("gen_ai.tool.name") == "deploys" for a in attrs)
    assert any(a.get("gen_ai.agent.name") == "change" for a in attrs)
