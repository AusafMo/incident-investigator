"""P0 spike: MAF agents served as real A2A servers and called in-process over ASGITransport."""

from agent_framework import Agent

from incident_investigator.experiments.a2a_host import (
    build_agent_app,
    build_agent_card,
    connect_in_process,
    intent_message,
)
from incident_investigator.application.intent import Budget, RequestEvidence
from incident_investigator.infrastructure.llm.scripted import ScriptedChatClient, call, last_tool_result, say


def pool_usage(service: str) -> str:
    """Return connection-pool usage for a service."""
    return f"{service}: pool in_use 10/10 since 10:02 [ev:met-0057]"


def responder(messages):
    result = last_tool_result(messages)
    return say(f"INFORM: {result}") if result else call("pool_usage", service="payments-db")


def request(**overrides) -> RequestEvidence:
    fields = dict(
        sender="orchestrator", recipient="observability", incident_id="INC-1",
        question="Is the payments-db pool saturated 09:50-10:30 UTC?", discriminates=["H1", "H2"],
        expected_output="pool in_use vs max per minute with evidence ids",
        done_criteria="answered with evidence ids or marked NO_DATA", budget=Budget(tool_calls=4, seconds=60),
    )
    fields.update(overrides)
    return RequestEvidence(**fields)


async def test_valid_intent_round_trips_through_a2a():
    seen, client = [], ScriptedChatClient(responder)
    agent = Agent(client, name="observability", tools=[pool_usage])

    async def on_intent(intent):
        seen.append(intent)

    card = build_agent_card("observability", "Investigates logs and metrics.")
    endpoint = connect_in_process(card, build_agent_app(agent, card, on_intent=on_intent))
    try:
        response = await endpoint.client.run(intent_message(request()))
    finally:
        await endpoint.aclose()

    assert "ev:met-0057" in response.text
    assert seen and seen[0].question.startswith("Is the payments-db pool")
    first_prompt = client.requests[0][-1].text
    assert first_prompt.startswith("REQUEST_EVIDENCE from orchestrator")
    assert "Done criteria: answered with evidence ids" in first_prompt


async def test_vague_intent_is_rejected_before_the_agent_runs():
    rejected, client = [], ScriptedChatClient(responder)
    agent = Agent(client, name="observability", tools=[pool_usage])

    async def on_reject(name, reason):
        rejected.append(reason)

    card = build_agent_card("observability", "Investigates logs and metrics.")
    endpoint = connect_in_process(card, build_agent_app(agent, card, on_reject=on_reject))
    vague = request().model_dump()
    vague.pop("done_criteria")
    message = intent_message(request())
    message.contents[0] = type(message.contents[0]).from_data(
        data=__import__("json").dumps(vague, default=str).encode(),
        media_type=message.contents[0].media_type,
    )
    try:
        response = await endpoint.client.run(message)
    finally:
        await endpoint.aclose()

    assert rejected and "done_criteria" in rejected[0]
    assert client.requests == []  # the model was never called
    assert "Rejected" in response.text
