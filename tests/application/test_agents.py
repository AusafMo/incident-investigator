"""P3: agents as A2A servers with state tools, the evidence gate, budgets and events (scripted LLM)."""

import pytest

from incident_investigator.application.a2a_runtime import A2ARuntime
from incident_investigator.application.agents.runtime import AgentFailure
from incident_investigator.application.intent import Budget, Inform, RequestEvidence
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.domain.events import EventType
from incident_investigator.infrastructure.llm.scripted import call, last_tool_result
from tests.application.harness import first_evidence_id, make_ctx, scripted, scripted_client
from tests.worlds import at

WINDOW = {"start": at(0), "end": at(40)}


def request(recipient="observability", task_id="T1-observability-1") -> RequestEvidence:
    return RequestEvidence(sender="orchestrator", recipient=recipient, incident_id="INC-TEST", round=1,
                           task_id=task_id, question="Is the payments-api DB pool saturated in the window?",
                           discriminates=["survey"], expected_output="pool usage vs baseline, with evidence ids",
                           done_criteria="answered with evidence ids or marked NO_DATA",
                           budget=Budget(tool_calls=4, seconds=60))


def runtime_with(ctx, responders: dict):
    return A2ARuntime(ctx, lambda role: scripted_client(responders[role.name]), roles=list(responders))


query = lambda _m: call("query_metric", service="payments-api", metric="db_pool_in_use", **WINDOW)  # noqa: E731


def submit(messages):
    return call("submit_findings", answer="Pool saturated at 10/10 from 10:02.", reasoning="Level shift 4 -> 10.",
                verification="Checked db_pool_in_use over the window.", evidence_refs=[first_evidence_id(messages)])


async def test_specialist_answers_a_request_with_an_inform_built_through_tools(tmp_path):
    ctx = await make_ctx(tmp_path)
    fact = lambda m: call("record_fact", claim="Pool in use is pinned at 10 from 10:02.",  # noqa: E731
                          evidence_ids=[first_evidence_id(m)])
    rt = runtime_with(ctx, {"observability": scripted(query, fact, submit)})
    submission, _ = await rt.ask(request(), "T1-observability-1")
    await rt.aclose()
    await ctx.data.aclose()

    assert isinstance(submission, Inform) and submission.evidence_refs[0].startswith("ev:met-")
    assert len(ctx.state.ledger.facts) == 1
    types = [(e.type, e.agent) for e in ctx.bus.events]
    assert (EventType.AGENT_ACTIVATED, "observability") in types
    assert (EventType.TOOL_CALLED, "observability") in types
    assert (EventType.LEDGER_WRITTEN, "observability") in types
    assert (EventType.LLM_USAGE, "observability") in types
    assert ctx.state.usage.tool_calls == 1 and ctx.state.usage.tokens > 0


async def test_unknown_evidence_is_rejected_then_corrected(tmp_path):
    ctx = await make_ctx(tmp_path)
    bad = lambda m: call("record_fact", claim="Pool pinned at cap from 10:02.", evidence_ids=["ev:met-00000000"])  # noqa: E731
    good = lambda m: call("record_fact", claim="Pool pinned at cap from 10:02.", evidence_ids=[first_evidence_id(m)])  # noqa: E731
    seen = []

    def check_then_good(m):
        seen.append(last_tool_result(m))
        return good(m)

    rt = runtime_with(ctx, {"observability": scripted(query, bad, check_then_good, submit)})
    await rt.ask(request(), "T1-observability-1")
    await rt.aclose()
    await ctx.data.aclose()

    assert "UnknownEvidence: ev:met-00000000" in seen[0]
    assert any(e.type == EventType.LEDGER_REJECTED for e in ctx.bus.events)
    assert len(ctx.state.ledger.facts) == 1


async def test_repeated_refusals_tell_the_model_to_move_on(tmp_path):
    ctx = await make_ctx(tmp_path)
    bad = lambda m: call("record_fact", claim="Pool pinned at cap from 10:02.", evidence_ids=["ev:met-00000000"])  # noqa: E731
    results = []

    def capture(step):
        def inner(m):
            results.append(last_tool_result(m))
            return step(m)
        return inner

    rt = runtime_with(ctx, {"observability": scripted(query, bad, capture(bad), capture(bad), capture(bad),
                                                      capture(submit))})
    await rt.ask(request(), "T1-observability-1")
    await rt.aclose()
    await ctx.data.aclose()
    assert "Stop retrying record_fact" in results[-1]


async def test_run_budget_stops_data_tools(tmp_path):
    ctx = await make_ctx(tmp_path, caps=BudgetCaps(tool_calls=0))
    outputs = []

    def after_query(m):
        outputs.append(last_tool_result(m))
        return call("submit_findings", answer="No data could be queried.", reasoning="Budget exhausted.",
                    verification="Nothing could be checked.", evidence_refs=[])

    rt = runtime_with(ctx, {"observability": scripted(query, after_query)})
    await rt.ask(request(), "T1-observability-1")
    await rt.aclose()
    await ctx.data.aclose()
    assert outputs[0].startswith("Not run: run budget exhausted")
    assert ctx.state.usage.tool_calls == 0


async def test_failing_agent_is_retried_once_then_reported(tmp_path):
    ctx = await make_ctx(tmp_path)

    def broken(_messages):
        raise RuntimeError("model endpoint down")

    rt = runtime_with(ctx, {"observability": broken})
    with pytest.raises(AgentFailure):
        await rt.ask(request(), "T1-observability-1")
    await rt.aclose()
    await ctx.data.aclose()
    failures = [e for e in ctx.bus.events if e.type == EventType.AGENT_FAILED]
    assert [f.payload["attempt"] for f in failures] == [1, 2]
