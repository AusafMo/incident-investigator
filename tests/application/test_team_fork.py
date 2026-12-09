"""The forked team: the multi-agent team's control loop, with every role started as a fork of one shared history."""

from types import SimpleNamespace

from incident_investigator.application.service import investigate
from incident_investigator.application.systems import SYSTEMS, runner_for
from incident_investigator.domain.events import EventType
from incident_investigator.domain.taxonomy import FaultCategory, Verdict
from incident_investigator.experiments import team_fork
from incident_investigator.infrastructure.llm.scripted import say
from tests.application.harness import make_ctx, offline_settings, scripted_client
from tests.application.test_orchestrator import multi_routes
from tests.worlds import write_world


def own_turn(responder):
    """Plays a multi-agent role's script on the fork's own part of the conversation (from its [Fork] message on),
    so the scripts written for fresh sessions run unchanged."""
    def respond(messages):
        starts = [i for i, m in enumerate(messages) if m.role == "user" and (m.text or "").startswith(team_fork.MARK)]
        return responder(messages[starts[-1]:] if starts else messages)
    return respond


def factory(routes, clients):
    def make(role):
        client = scripted_client(own_turn(routes[role.name]))
        clients[role.name] = client
        return client
    return make


async def test_registered():
    assert "team-fork" in SYSTEMS and runner_for("team-fork") is team_fork.run_team_fork


async def test_every_role_shares_one_prompt_prefix_and_runs_only_its_own_tools(tmp_path):
    ctx = await make_ctx(tmp_path)
    rt = team_fork.TeamForkRuntime(ctx, lambda role: scripted_client(lambda m: say("x")))
    await ctx.data.aclose()
    specs = {name: [t.to_json_schema_spec() for t in a.default_options["tools"]] for name, a in rt.agents.items()}
    prompts = {a.default_options["instructions"] for a in rt.agents.values()}
    assert len(prompts) == 1 and next(iter(prompts)).startswith(team_fork.TEAM)
    first = next(iter(specs.values()))
    assert all(s == first for s in specs.values())  # same tools, same order, same schemas
    assert {"submit_plan", "submit_findings", "submit_ranking", "submit_verdict", "submit_report",
            "query_metric", "list_deployments"} <= {s["function"]["name"] for s in first}
    scope = next(m for m in rt.agents["critic"].middleware if isinstance(m, team_fork.RoleScope))
    for name, runs in (("query_metric", False), ("submit_report", False), ("submit_verdict", True)):
        call = SimpleNamespace(function=SimpleNamespace(name=name), result=None)
        ran = []

        async def call_next():
            ran.append(1)

        await scope.process(call, call_next)
        assert bool(ran) is runs and (runs or "not one of the critic's tools" in call.result)


async def test_a_full_investigation_where_each_role_inherits_the_team_history(tmp_path):
    clients = {}
    result = await investigate(write_world(tmp_path / "w"), offline_settings(tmp_path), system="team-fork",
                               client_factory=factory(multi_routes(), clients), connector_timeout=0.05)
    r = result.report
    assert r.verdict == Verdict.CONCLUSIVE
    assert r.root_cause.service == "payments-api" and r.root_cause.category == FaultCategory.CONFIG_CHANGE

    def turns(request):
        return [m.text.split(":")[0] for m in request if m.role == "user" and (m.text or "").startswith(team_fork.MARK)]

    def results(request):
        return " ".join(str(c.result) for m in request for c in m.contents if c.type == "function_result")

    # The first fork starts from nothing but its own role message.
    first = clients["reasoning"].requests[0]
    assert turns(first) == [f"{team_fork.MARK} From here you are the reasoning"]
    # Observability and change were dispatched together: both forked from the same trunk (initial hypotheses, plan).
    obs, chg = clients["observability"].requests[0], clients["change"].requests[0]
    assert turns(obs)[:-1] == turns(chg)[:-1] and turns(obs)[-2].endswith("orchestrator")
    assert [m.text for m in obs[:-1]] == [m.text for m in chg[:-1]]
    # The critic, later, inherits everything: every earlier role's turn, with the raw tool results.
    critic = clients["critic"].requests[0]
    roles = [t.rsplit(" ", 1)[-1] for t in turns(critic)]
    assert roles[0] == "reasoning" and roles[-1] == "critic"
    assert {"orchestrator", "observability", "change"} <= set(roles)
    assert roles.index("orchestrator") < roles.index("observability") < roles.index("change") < len(roles) - 2
    assert "db_pool_in_use" in results(critic) and "pool_size" in results(critic)
    # Merged in start order, so the trunk is deterministic even though the two forks ran concurrently.
    assert roles.index("observability") < roles.index("change")
    activated = [e.agent for e in result.ctx.bus.events if e.type == EventType.AGENT_ACTIVATED]
    assert {"reasoning", "orchestrator", "observability", "change", "critic", "reporter"} <= set(activated)
