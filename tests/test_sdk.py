"""The public SDK: the docs/SDK.md example runs offline, a custom connector backs a live slot, and the core runs the
default system with none of the optional extras installed."""

import json
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import incident_investigator
from incident_investigator import Connector, Evidence, Investigator, SourceKind, ToolResult, connector_source
from incident_investigator.domain.events import EventType
from incident_investigator.infrastructure.llm.scripted import call, last_tool_result, say
from tests.application.harness import offline_settings, scripted, scripted_client
from tests.worlds import at

ROOT = Path(__file__).resolve().parent.parent
SDK_DOC = ROOT / "docs" / "SDK.md"


def example_code() -> str:
    text = SDK_DOC.read_text()
    marker = text.index("<!-- sdk-example")
    return re.search(r"```python\n(.*?)```", text[marker:], re.DOTALL).group(1)


def investigator_that_reports(messages):
    """A scripted investigator for any world: read the state, then report inconclusive."""
    return scripted(lambda m: call("view_state"),
                    lambda m: call("submit_report", summary="Scripted: nothing examined.", verdict="inconclusive",
                                   missing_evidence=["everything; this is a scripted run"]))(messages)


async def test_the_documented_example_runs_offline(tmp_path, monkeypatch, capsys):
    shutil.copytree(ROOT / "data" / "scenarios" / "sc-01", tmp_path / "data" / "scenarios" / "sc-01")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_MODEL", "scripted-model")
    monkeypatch.setenv("LLM_API_KEY", "not-a-real-key")
    made = []

    def scripted_factory(settings):
        def make(role):
            made.append(role.name)
            return scripted_client(investigator_that_reports)
        return make

    # The example builds its clients the way every run does; swap in the scripted model there.
    monkeypatch.setattr("incident_investigator.application.service.default_client_factory", scripted_factory)
    namespace = {"__name__": "sdk_example"}
    exec(compile(example_code(), str(SDK_DOC), "exec"), namespace)  # noqa: S102 - our own documentation
    await namespace["main"]()

    out = capsys.readouterr().out
    assert "INC-5101: inconclusive" in out
    assert made[0] == "critic" and "single-agent" in made  # single-verified: the verifier and the investigator
    run_dir = next((tmp_path / "runs").iterdir())
    assert {"events.jsonl", "report.json", "state.json"} <= {p.name for p in run_dir.iterdir()}
    assert json.loads((run_dir / "meta.json").read_text())["system"] == "single-verified"


class CannedTickets(Connector):
    name = "canned-tickets"
    category = "work/issues"
    kind = SourceKind.TICKETS

    async def search_tickets(self, query: str, start: str, end: str) -> ToolResult:
        args = {"query": query, "start": start, "end": end}

        async def fetch() -> Evidence | None:
            return self.evidence(query=args, summary="T-9 checkout fails since 10:02 after the pool change",
                                 records=[{"id": "T-9"}])

        return await self.run("search_tickets", args, fetch)


async def test_a_custom_connector_backs_its_slot_in_a_live_run(tmp_path):
    seen = []

    def investigator(messages):
        result = last_tool_result(messages)
        if result is not None:
            seen.append(result)
        return scripted(lambda m: call("search_tickets", query="checkout", start=at(-30), end=at(40)),
                        lambda m: call("submit_report", summary="See T-9.", verdict="inconclusive"))(messages)

    settings = offline_settings(tmp_path).model_copy(update={"data_plane": "live"})
    sdk = Investigator(settings=settings, system="single-agent", sources=[connector_source("tickets", CannedTickets)],
                       client_factory=lambda role: scripted_client(investigator))
    incident = json.loads((ROOT / "data" / "scenarios" / "sc-01" / "incident.json").read_text())
    run = await sdk.run(incident)
    assert run.ctx.data.tickets.name == "canned-tickets"
    assert any("T-9 checkout fails" in text for text in seen)
    called = [e.payload for e in run.ctx.bus.events if e.type == EventType.TOOL_CALLED]
    assert {"tool": "search_tickets", "connector": "canned-tickets"}.items() <= called[0].items()


async def test_a_custom_connector_must_fit_a_known_slot_and_declare_its_category(tmp_path):
    with pytest.raises(ValueError, match="unknown slot"):
        connector_source("pager", CannedTickets)
    settings = offline_settings(tmp_path).model_copy(update={"data_plane": "live"})
    sdk = Investigator(settings=settings, sources=[connector_source("metrics", CannedTickets)],
                       client_factory=lambda role: scripted_client(investigator_that_reports))
    with pytest.raises(ValueError, match="the metrics slot needs 'observability/metrics'"):
        await sdk.run(json.loads((ROOT / "data" / "scenarios" / "sc-01" / "incident.json").read_text()))


def test_the_public_names_resolve():
    for name in incident_investigator.__all__:
        assert getattr(incident_investigator, name) is not None


BLOCKED = ("a2a", "agent_framework_a2a", "opentelemetry.sdk", "kubernetes")
CORE_ONLY = textwrap.dedent(f"""
    import asyncio, importlib.abc, sys, tempfile
    from pathlib import Path

    BLOCKED = {BLOCKED!r}

    class Block(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if any(name == b or name.startswith(b + ".") for b in BLOCKED):
                raise ModuleNotFoundError(f"No module named {{name!r}} (blocked: not installed)", name=name)
            return None

    sys.meta_path.insert(0, Block())
    for name in list(sys.modules):
        if any(name == b or name.startswith(b + ".") for b in BLOCKED):
            del sys.modules[name]

    from incident_investigator import Investigator
    from incident_investigator.infrastructure.llm.client import function_invocation_config
    from incident_investigator.infrastructure.llm.scripted import ScriptedChatClient
    from tests.application.harness import offline_settings
    from tests.application.parity import _routes
    from tests.worlds import write_world

    async def main():
        tmp = Path(tempfile.mkdtemp())
        routes = _routes("single-verified", "normal")
        factory = lambda role: ScriptedChatClient(routes[role.name],
                                                  function_invocation_configuration=function_invocation_config())
        run = await Investigator(settings=offline_settings(tmp), client_factory=factory).run_scenario(
            write_world(tmp / "w"), connector_timeout=0.05)
        assert run.report.verdict == "conclusive", run.report.verdict
        assert run.ctx.state.critic_approved
        try:
            import incident_investigator.experiments  # noqa: F401
        except ModuleNotFoundError as exc:
            print("experiments:", type(exc).__name__)
        loaded = [m for m in sys.modules if any(m == b or m.startswith(b + ".") for b in BLOCKED)]
        print("blocked modules loaded:", loaded)
        print("verdict:", run.report.verdict)

    asyncio.run(main())
""")


def test_core_runs_the_default_system_without_the_extras():
    done = subprocess.run([sys.executable, "-c", CORE_ONLY], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-3000:]
    assert "verdict: conclusive" in done.stdout
    assert "blocked modules loaded: []" in done.stdout
    assert "experiments: ExperimentsNotInstalled" in done.stdout
