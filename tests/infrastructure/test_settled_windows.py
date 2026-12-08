"""Live queries whose window reaches the present reproduce when re-run later (the critic's evidence re-check).

The source keeps receiving data while the investigation runs: new points and lines after the first query, and a
line that arrives late with a timestamp inside the queried window. The first call settles its window to
`now - ingest delay` and records the settled bounds in its tool_result event; re-running those recorded args later
must return the same content-hashed evidence id.
"""

from datetime import timedelta

import pytest

from incident_investigator.application import recheck
from incident_investigator.application.run_context import EventBus, RunContext
from incident_investigator.application.tools import data_tools
from incident_investigator.domain.evidence import ToolStatus
from incident_investigator.domain.graph import InvestigationState
from incident_investigator.domain.hypotheses import Directness, EvidenceLabel, Relation, Strength
from incident_investigator.domain.taxonomy import FaultCategory
from incident_investigator.infrastructure.catalog import Catalog
from incident_investigator.infrastructure.connectors.base import _no_events, iso
from incident_investigator.infrastructure.connectors.live import build_live_data_plane
from incident_investigator.infrastructure.connectors.mcp.grafana import GRAFANA_TOOLS, GrafanaOptions
from incident_investigator.infrastructure.connectors.mcp.session import McpServerConfig
from incident_investigator.infrastructure.connectors.registry import build_data_plane
from incident_investigator.simulation.mcp_fake import grafana_server
from incident_investigator.simulation.upstreams import asgi_transports, build_upstreams, repo_map
from incident_investigator.simulation.world import LogLine, World
from tests.application.harness import EV, offline_settings
from tests.worlds import T0, at, write_world


async def mcp_plane(tmp_path, on_event=_no_events):
    """A data plane whose metrics and logs come from the fake mcp-grafana over a world we can keep adding to."""
    world = World.load(write_world(tmp_path / "w"))
    up = build_upstreams(world, timeout_delay=0.2)
    plane = build_data_plane(base_urls=up.base_urls, repos=repo_map(world), transports=asgi_transports(up),
                             store_dir=tmp_path / "s", grafana_options=GrafanaOptions(), on_event=on_event,
                             grafana=McpServerConfig(name="grafana", transport="memory", tools=GRAFANA_TOOLS,
                                                     server=grafana_server(world)))
    await plane.open()
    return world, plane


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def record(connector, events):
    async def hook(kind, payload):
        if kind == "tool_result":
            events.append(payload)
    connector.on_event = hook


def arrive(world, minute: float) -> None:
    """Data that reaches the source after the first query, timestamped `minute` after T0."""
    ts = T0 + timedelta(minutes=minute)
    world.logs.append(LogLine(ts=ts, service="payments-api", level="ERROR", message="late arrival"))
    series = next(s for s in world.series if s.metric == "db_pool_in_use")
    series.points.append((ts, 99.0))
    series.points.sort()


async def test_a_window_reaching_the_present_reproduces_on_rerun(tmp_path):
    world, plane = await mcp_plane(tmp_path)
    try:
        clock = Clock(T0 + timedelta(minutes=40))  # the incident is ongoing: "now" is inside the window asked for
        calls = [(plane.logs, "query_logs", {"service": "payments-api", "start": at(0), "end": at(60)}),
                 (plane.metrics, "query_metric", {"service": "payments-api", "metric": "db_pool_in_use",
                                                  "start": at(0), "end": at(60)}),
                 (plane.logs, "scan_errors", {"start": at(-30), "end": at(60), "pivot": at(10)})]
        first, events = [], []
        for connector, tool, args in calls:
            connector.clock, connector.ingest_delay = clock, 60.0
            record(connector, events)
            first.append(await getattr(connector, tool)(**args))
        assert all(r.status == ToolStatus.OK for r in first)
        settled = iso(T0 + timedelta(minutes=39))
        assert all(e["args"]["end"] == settled for e in events)  # the recorded args are the settled window

        # Ten minutes later: data within the ingestion delay of the first query, and new data since.
        for minute in (39.5, 45):
            arrive(world, minute)
        clock.now += timedelta(minutes=10)
        for (connector, tool, _), event, before in zip(calls, list(events), first, strict=True):
            connector.cache = {}  # the re-check bypasses the per-run cache
            again = await getattr(connector, tool)(**event["args"])
            assert again.evidence.id == before.evidence.id, tool
            connector.cache = {}
            fresh = await getattr(connector, tool)(**{**event["args"], "end": at(60)})  # the unsettled window
            assert fresh.evidence.id != before.evidence.id, tool  # the source really did change
    finally:
        await plane.aclose()


def test_live_plane_settles_every_connector(tmp_path):
    from incident_investigator.config import Settings

    catalog = Catalog.model_validate({"services": [{"name": "payments", "repo": "example-org/payments"}]})
    settings = Settings(_env_file=None, data_plane="live", ingest_delay_seconds=120)
    clock = Clock(T0)
    plane = build_live_data_plane(settings, catalog=catalog, kb=None, work_dir=tmp_path, clock=clock)
    assert plane.deploys is not None
    assert all(c.clock is clock and c.ingest_delay == 120 for c in plane.connectors())
    start, end = plane.deploys.settle(at(-30), at(30))
    assert (start, end) == (at(-30), iso(T0 - timedelta(minutes=2)))


@pytest.mark.parametrize("settle", [True, False])
async def test_the_critics_recheck_reproduces_live_evidence(tmp_path, settle):
    """Through the real path: agent tools record the calls, recheck.run re-runs what the events recorded."""
    bus = EventBus("run-test")

    async def on_event(kind, payload):
        bus.emit(kind, **payload)

    world, plane = await mcp_plane(tmp_path, on_event)
    try:
        clock = Clock(T0 + timedelta(minutes=40))
        if settle:
            for connector in plane.connectors():
                connector.clock = clock
        ctx = RunContext(run_id="run-test", system="single-verified", state=InvestigationState(world.incident),
                         data=plane, bus=bus, settings=offline_settings(tmp_path))
        tools = {f.__name__: f for f in data_tools(ctx, "single-verified",
                                                   {"observability/metrics", "observability/logs"})}
        window = {"start": at(0), "end": at(60)}  # reaches past "now": the incident is still going on
        met = EV.search(await tools["query_metric"]("payments-api", "db_pool_in_use", **window)).group(0)
        log = EV.search(await tools["query_logs"]("payments-api", level="ERROR", **window)).group(0)
        st = ctx.state
        h1 = st.board.propose("Pool exhausted", "payments-api", FaultCategory.RESOURCE_EXHAUSTION, by="r", round=1)
        for eid in (met, log):
            st.board.label(EvidenceLabel(evidence_id=eid, hypothesis_id=h1.id, relation=Relation.SUPPORTS,
                                         directness=Directness.DIRECT, strength=Strength.STRONG, rationale="test",
                                         labelled_by="r", round=1), set(st.ledger.evidence))
        st.round = 1
        ctx.current_task["critic"] = "T1-critic-1"

        for minute in (39.5, 45):  # a late line inside the ingestion delay, then new data
            arrive(world, minute)
        clock.now += timedelta(minutes=10)
        rc = await recheck.run(ctx, h1.id)
        assert {i.evidence_id for i in rc.items} == {met, log}
        if settle:
            assert rc.passed, rc.describe()
        else:  # control: without settling, the same re-check diverges on the data that arrived
            assert not rc.passed and all(i.outcome == recheck.Outcome.DIVERGED for i in rc.items)
    finally:
        await plane.aclose()
