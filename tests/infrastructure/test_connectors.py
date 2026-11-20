"""Contract tests: each connector against its synthetic upstream, plus every fault path."""

import pytest

from incident_investigator.domain.evidence import Completeness, ErrorKind, ToolStatus
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.infrastructure.connectors.registry import build_data_plane
from incident_investigator.simulation.local_server import serve_locally
from incident_investigator.simulation.upstreams import asgi_transports, build_upstreams, repo_map
from incident_investigator.simulation.world import World
from tests.worlds import at, write_world

WINDOW = {"start": at(0), "end": at(40)}


async def plane_for(tmp_path, faults=None, **kwargs):
    world = World.load(write_world(tmp_path, faults))
    up = build_upstreams(world, timeout_delay=0.2)
    events = []

    async def on_event(kind, payload):
        events.append((kind, payload))

    plane = build_data_plane(base_urls=up.base_urls, repos=repo_map(world), transports=asgi_transports(up),
                             timeout=0.05, store_dir=tmp_path / "store", on_event=on_event, **kwargs)
    return plane, up, events


async def test_metrics_summary_finds_the_shift_and_ids_are_stable(tmp_path):
    plane, _, events = await plane_for(tmp_path)
    r1 = await plane.metrics.query_metric("payments-api", "db_pool_in_use", **WINDOW)
    r2 = await plane.metrics.query_metric("payments-api", "db_pool_in_use", **WINDOW)
    await plane.aclose()
    assert r1.status == ToolStatus.OK and r1.evidence.id.startswith("ev:met-")
    assert "shift at 10:02 from ~4 to ~10" in r1.evidence.summary
    assert r2.cached and r2.evidence.id == r1.evidence.id
    assert [k for k, _ in events].count("tool_called") == 1


async def test_logs_group_templates_and_filter(tmp_path):
    plane, _, _ = await plane_for(tmp_path)
    r = await plane.logs.query_logs("payments-api", level="error", **WINDOW)
    none = await plane.logs.query_logs("payments-api", contains="no such text", **WINDOW)
    await plane.aclose()
    assert "x40" in r.evidence.summary and "PoolTimeoutError" in r.evidence.summary and "ERROR=40" in r.evidence.summary
    assert none.status == ToolStatus.NO_DATA


async def test_deployments_show_rollout_start_and_pipeline_completion(tmp_path):
    plane, _, _ = await plane_for(tmp_path)
    r = await plane.deploys.list_deployments("payments-api", **WINDOW)
    diff = await plane.diffs.compare_versions("payments-api", "v2.13.2", "v2.14.0")
    unknown = await plane.deploys.list_deployments("no-such-service", **WINDOW)
    await plane.aclose()
    assert "in_progress 2026-11-20 10:01, success 2026-11-20 10:09" in r.evidence.summary
    assert "+pool_size: 10" in diff.evidence.summary and diff.evidence.id.startswith("ev:cfg-")
    assert unknown.status == ToolStatus.NO_DATA


async def test_fixture_backed_sources(tmp_path):
    plane, _, _ = await plane_for(tmp_path)
    topo = await plane.context.topology("payments-api")
    base = await plane.context.baselines("payments-api")
    traces = await plane.traces.search_traces("payments-api", status="error", **WINDOW)
    tickets = await plane.tickets.search_tickets("payment failed", **WINDOW)
    history = await plane.history.similar_incidents("pool exhaustion", service="payments-api")
    flags = await plane.flags.flag_history(start=at(-200), end=at(40))
    await plane.aclose()
    assert "payments-api" in topo.evidence.summary and "web-checkout" in topo.evidence.summary
    assert "normal db_pool_in_use: 4.5" in base.evidence.summary
    assert "wait=pool.acquire x10" in traces.evidence.summary
    assert "SUP-1" in tickets.evidence.summary and "INC-0900" in history.evidence.summary
    assert "new_checkout_ui" in flags.evidence.summary


async def test_timeout_once_is_retried_then_succeeds(tmp_path):
    plane, up, events = await plane_for(tmp_path, [{"source": "metrics", "kind": "timeout", "times": 1}])
    r = await plane.metrics.query_metric("payments-api", "db_pool_in_use", **WINDOW)
    await plane.aclose()
    assert r.status == ToolStatus.OK and r.attempts == 2
    assert any(k == "tool_retry" and p["error_kind"] == "timeout" for k, p in events)


async def test_permanent_timeout_exhausts_retries_then_opens_the_circuit(tmp_path):
    plane, _, events = await plane_for(tmp_path, [{"source": "metrics", "kind": "timeout"}])
    first = await plane.metrics.query_metric("payments-api", "db_pool_in_use", **WINDOW)
    second = await plane.metrics.query_metric("payments-api", "psp_latency_p99_ms", **WINDOW)
    other = await plane.logs.query_logs("payments-api", **WINDOW)
    await plane.aclose()
    assert first.status == ToolStatus.ERROR and first.error_kind == ErrorKind.TIMEOUT and first.attempts == 3
    assert second.error_kind == ErrorKind.CIRCUIT_OPEN
    assert other.status == ToolStatus.OK  # breakers are per source
    assert any(k == "circuit_opened" for k, _ in events)


async def test_rate_limit_is_retried(tmp_path):
    plane, _, _ = await plane_for(tmp_path, [{"source": "logs", "kind": "rate_limited", "times": 2}])
    r = await plane.logs.query_logs("payments-api", **WINDOW)
    await plane.aclose()
    assert r.status == ToolStatus.OK and r.attempts == 3


async def test_partial_and_no_data(tmp_path):
    plane, _, _ = await plane_for(tmp_path, [{"source": "logs", "kind": "partial", "coverage": 0.35},
                                             {"source": "traces", "kind": "no_data"}])
    logs = await plane.logs.query_logs("payments-api", **WINDOW)
    traces = await plane.traces.search_traces("payments-api", **WINDOW)
    await plane.aclose()
    assert logs.status == ToolStatus.PARTIAL and logs.evidence.completeness == Completeness.PARTIAL
    assert "WARNING: partial response: 35%" in logs.evidence.summary
    assert traces.status == ToolStatus.NO_DATA


async def test_unsupported_query_is_a_permanent_error_without_retries(tmp_path):
    plane, _, events = await plane_for(tmp_path)
    r = await plane.metrics.query_metric("payments-api", "rate(db_pool_in_use[5m])", **WINDOW)
    await plane.aclose()
    assert r.status == ToolStatus.ERROR and r.error_kind == ErrorKind.INVALID_REQUEST and r.attempts == 1
    assert not any(k == "tool_retry" for k, _ in events)


async def test_web_search_is_gated(tmp_path):
    plane, _, _ = await plane_for(tmp_path, web_searches=0)
    off = await plane.web.search_error("ArrowInvalid", "pyarrow", "does it drop rows or batches?")
    vague = await plane.web.search_error("ArrowInvalid", "pyarrow", "")
    await plane.aclose()
    assert off.error_kind == ErrorKind.UNAVAILABLE and "not configured" in off.error
    assert vague.error_kind == ErrorKind.INVALID_REQUEST

    plane, _, _ = await plane_for(tmp_path / "b", web_mcp_url="http://unused", web_searches=0)
    spent = await plane.web.search_error("ArrowInvalid", "pyarrow", "does it drop rows or batches?")
    await plane.aclose()
    assert spent.error_kind == ErrorKind.BUDGET_EXHAUSTED


async def test_slack_sdk_posts_to_the_synthetic_slack(tmp_path):
    _, up, _ = await plane_for(tmp_path)
    async with serve_locally(up.apps["slack"]) as url:
        slack = SlackNotifier(token="xoxb-synthetic", channel="C-INC", base_url=f"{url}/api/")
        ts = await slack.post("Investigating INC-TEST")
        await slack.update(ts, "Investigating INC-TEST (update)")
    assert up.slack.messages[0]["text"] == "Investigating INC-TEST (update)"
    assert up.slack.messages[0]["channel"] == "C-INC"
