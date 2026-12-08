"""The fork system: forks once when a second hypothesis is proposed, splits the remaining budget, merges conclusions."""

from types import SimpleNamespace

from agent_framework import Content, Message

from incident_investigator.experiments import fork
from incident_investigator.application.recheck import RECHECK_QUERIES
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.domain.events import EventType
from incident_investigator.domain.hypotheses import Directness, EvidenceLabel, Relation, Strength
from incident_investigator.domain.taxonomy import FaultCategory
from incident_investigator.infrastructure.llm.scripted import call, say
from tests.application.harness import make_ctx, scripted_client
from tests.application.test_verifier import ctx_with_strong_leader
from tests.domain.factories import evidence
from tests.worlds import at

WINDOW = {"start": at(0), "end": at(40)}


async def ctx_with_open_race(tmp_path, caps=None):
    """Two active hypotheses with one weak supporting label each: nobody leads clearly."""
    ctx = await make_ctx(tmp_path, caps=caps)
    ctx.system = "fork"
    st = ctx.state
    for eid in ("ev:met-11111111", "ev:log-22222222"):
        st.ledger.register_evidence(evidence(eid))
    h1 = st.board.propose("Pool exhausted", "payments-api", FaultCategory.RESOURCE_EXHAUSTION, by="r", round=1)
    h2 = st.board.propose("Slow queries", "payments-db", FaultCategory.DEPENDENCY_OUTAGE, by="r", round=1)
    for eid, h in (("ev:met-11111111", h1.id), ("ev:log-22222222", h2.id)):
        st.board.label(EvidenceLabel(evidence_id=eid, hypothesis_id=h, relation=Relation.SUPPORTS,
                                     directness=Directness.CORRELATED, strength=Strength.WEAK, rationale="t",
                                     labelled_by="r", round=1), set(st.ledger.evidence))
    return ctx


def fork_responder(queries: int):
    """A fork that runs `queries` metric queries, then answers in text."""
    def respond(messages):
        done = sum(1 for m in messages[-(2 * queries + 2):] for c in m.contents if c.type == "function_result")
        if done < queries:
            return call("query_metric", service="payments-api", metric="db_pool_in_use", **WINDOW)
        return say("SUPPORTED: pool pinned at cap; see the evidence above.")
    return respond


HISTORY = [Message(role="user", contents=[Content.from_text("Investigate INC-TEST.")]),
           Message(role="tool", contents=[Content.from_function_result("c1", result="proposed H2")])]


def forker(ctx, queries=2, clients=None):
    made = clients if clients is not None else []

    def factory(role):
        client = scripted_client(fork_responder(queries))
        made.append(client)
        return client

    return fork.Forker(ctx, factory, parent_tools=[]), made


async def trigger(f, name="propose_hypothesis"):
    """One tool call through the trigger, then the forker's turn before the next model call."""
    ctx = SimpleNamespace(function=SimpleNamespace(name=name), result="ok")

    async def call_next():
        return None

    await fork.ForkTrigger(f).process(ctx, call_next)
    messages = [Message(role=m.role, contents=list(m.contents)) for m in HISTORY]
    await f.process(SimpleNamespace(messages=messages), call_next)
    return messages[-1].contents[-1].result


async def test_no_fork_when_a_leader_is_clear(tmp_path):
    ctx = await ctx_with_strong_leader(tmp_path)
    assert fork.fork_targets(ctx) == []


async def test_forks_once_per_active_hypothesis_and_merges_their_conclusions(tmp_path):
    ctx = await ctx_with_open_race(tmp_path)
    assert [r["id"] for r in fork.fork_targets(ctx)] == ["H1", "H2"]
    f, clients = forker(ctx)
    out = await trigger(f)
    await ctx.data.aclose()
    assert len(clients) == 2 and f.done and out.startswith("proposed H2")
    assert "[Forked]" in out and "fork-H1: SUPPORTED" in out and "fork-H2: SUPPORTED" in out
    activated = [e for e in ctx.bus.events if e.type == EventType.AGENT_ACTIVATED]
    assert {e.agent for e in activated} == {"fork-H1", "fork-H2"}
    # Each fork started from the parent's whole conversation and got its own instruction.
    first = [c.requests[0] for c in clients]
    assert all(r[0].text == "Investigate INC-TEST." and r[1].role == "tool" and "FORK" in r[-1].text for r in first)
    # Only once: a later proposal does not fork again.
    assert await trigger(f) == "proposed H2" and len(clients) == 2


async def test_fork_budget_is_split_and_respected(tmp_path):
    caps = BudgetCaps(tool_calls=20)
    ctx = await ctx_with_open_race(tmp_path, caps=caps)
    share = fork.fork_budget(ctx, 2)
    assert share == int((20 - RECHECK_QUERIES) * fork.FORK_SHARE) // 2
    f, _ = forker(ctx, queries=50)  # forks that would query forever
    await trigger(f)
    await ctx.data.aclose()
    per_fork = {}
    for e in ctx.bus.events:
        if e.type == EventType.TOOL_CALLED and e.agent and e.agent.startswith("fork-"):
            per_fork[e.agent] = per_fork.get(e.agent, 0) + 1
    assert per_fork and all(n <= share for n in per_fork.values())
    assert ctx.state.usage.tool_calls <= caps.tool_calls - RECHECK_QUERIES


async def test_only_a_proposal_triggers_and_low_budget_skips(tmp_path):
    ctx = await ctx_with_open_race(tmp_path)
    f, clients = forker(ctx)
    assert await trigger(f, name="label_evidence") == "proposed H2" and not clients and not f.armed
    ctx2 = await ctx_with_open_race(tmp_path / "b", caps=BudgetCaps(tool_calls=RECHECK_QUERIES + 2))
    f2, clients2 = forker(ctx2)
    assert await trigger(f2) == "proposed H2" and not clients2 and not f2.done
    await ctx.data.aclose()
    await ctx2.data.aclose()


async def test_forks_may_not_report_or_verify():
    guard = fork.ParentOnly()
    for name in ("submit_report", "verify"):
        ctx = SimpleNamespace(function=SimpleNamespace(name=name), result=None)
        ran = []

        async def call_next():
            ran.append(1)

        await guard.process(ctx, call_next)
        assert not ran and "you are a fork" in ctx.result


async def test_one_proposal_does_not_fork(tmp_path):
    ctx = await make_ctx(tmp_path)
    ctx.state.board.propose("Pool exhausted", "payments-api", FaultCategory.RESOURCE_EXHAUSTION, by="r", round=1)
    f, clients = forker(ctx)
    await trigger(f)
    await ctx.data.aclose()
    assert not clients and not f.done


async def test_inside_an_agent_the_fork_fires_after_the_second_proposal_and_its_notes_stay(tmp_path):
    """Through a real agent loop: two proposals in one turn (run concurrently by MAF), then the fork, before
    the investigator's next model call; the notes stay in the conversation for later calls."""
    from agent_framework import Agent

    from incident_investigator.application.tools import state_tools

    ctx = await make_ctx(tmp_path)
    ctx.system = "fork"
    ctx.current_task["fork"] = "T1-fork-1"
    requests = []

    def parent(messages):
        requests.append(list(messages))
        if len(requests) == 1:
            return (call("propose_hypothesis", statement="Pool exhausted under load", service="payments-api",
                         category="resource_exhaustion", upstream_considered="payments-db looked healthy throughout")
                    + call("propose_hypothesis", statement="Database slow after a deploy", service="payments-db",
                           category="dependency_outage", upstream_considered="the network layer showed no errors"))
        if len(requests) == 2:
            return call("view_state")
        return say("done")

    forker = fork.Forker(ctx, lambda role: scripted_client(lambda m: say("UNCLEAR: nothing found")), [])
    agent = Agent(scripted_client(parent), name="fork",
                  tools=state_tools(ctx, "fork", {"propose_hypothesis", "view_state"}),
                  middleware=[fork.ForkTrigger(forker), forker])
    await agent.run("go")
    await ctx.data.aclose()
    assert forker.done

    def results(msgs):
        return [str(c.result) for m in msgs for c in m.contents if c.type == "function_result"]

    second, third = results(requests[1]), results(requests[2])
    assert len(second) == 2 and "[Forked]" in second[-1] and "fork-H1: UNCLEAR" in second[-1]
    assert "fork-H2: UNCLEAR" in second[-1] and "[Forked]" in third[1]


async def test_checkpoint_asks_once_for_hypotheses_after_a_third_of_the_queries(tmp_path):
    ctx = await make_ctx(tmp_path, caps=BudgetCaps(tool_calls=30))
    cp = fork.ProposeCheckpoint(ctx)

    async def call_next():
        return None

    async def data_call(name="query_metric"):
        c = SimpleNamespace(function=SimpleNamespace(name=name), result="rows")
        await cp.process(c, call_next)
        return c.result

    ctx.state.usage.tool_calls = 9
    assert await data_call() == "rows"  # under a third
    ctx.state.usage.tool_calls = 10
    assert await data_call(name="view_state") == "rows"  # not a data tool
    assert await data_call() == "rows" + fork.CHECKPOINT_NOTE
    assert await data_call() == "rows"  # once
    await ctx.data.aclose()


async def test_checkpoint_is_silent_when_hypotheses_are_already_competing(tmp_path):
    ctx = await ctx_with_open_race(tmp_path, caps=BudgetCaps(tool_calls=30))
    ctx.state.usage.tool_calls = 12
    cp = fork.ProposeCheckpoint(ctx)
    c = SimpleNamespace(function=SimpleNamespace(name="query_metric"), result="rows")

    async def call_next():
        return None

    await cp.process(c, call_next)
    await ctx.data.aclose()
    assert c.result == "rows" and cp.done


def test_the_control_system_is_registered():
    from incident_investigator.application.systems import SYSTEMS, runner_for
    assert "fork-checkpoint" in SYSTEMS and runner_for("fork-checkpoint") is fork.run_fork_checkpoint
