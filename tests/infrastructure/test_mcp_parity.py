"""The MCP code path against in-process fakes of the official Grafana and Kubernetes MCP servers.

Same world, two backends: the native HTTP connectors (simulated Prometheus/Loki/fixtures) and the MCP-backed
connectors (fake mcp-grafana / kubernetes-mcp-server built with the official `mcp` SDK). The agent-facing
results must agree.
"""

import json
from pathlib import Path

import pytest

from incident_investigator.domain.evidence import Completeness, ErrorKind, ToolStatus
from incident_investigator.infrastructure.connectors.mcp.grafana import GRAFANA_TOOLS, GrafanaOptions
from incident_investigator.infrastructure.connectors.mcp.kubernetes import KUBERNETES_TOOLS
from incident_investigator.infrastructure.connectors.mcp.session import McpServerConfig, classify
from incident_investigator.infrastructure.connectors.base import PermanentError, TransientError
from incident_investigator.infrastructure.connectors.registry import build_data_plane
from incident_investigator.simulation.mcp_fake import grafana_server, kubernetes_server
from incident_investigator.simulation.upstreams import asgi_transports, build_upstreams, repo_map
from incident_investigator.simulation.world import World
from tests.worlds import at, write_world

FIXTURES = Path(__file__).parent.parent / "fixtures" / "mcp"
WINDOW = {"start": at(0), "end": at(40)}
WIDE = {"start": at(-30), "end": at(40)}


def _objects(scenario: Path) -> None:
    (scenario / "world" / "objects.jsonl").write_text("".join(json.dumps(o) + "\n" for o in [
        {"kind": "Deployment", "name": "payments-api", "at": at(-60),
         "spec": {"containers": [{"name": "app", "env": {"DB_POOL_SIZE": "50"}}]}},
        {"kind": "Deployment", "name": "payments-api", "at": at(11),
         "spec": {"containers": [{"name": "app", "env": {"DB_POOL_SIZE": "10"}}]}},
        {"kind": "ConfigMap", "name": "payments-config", "at": at(-60), "spec": {"timeout": "5s"}},
        {"kind": "ConfigMap", "name": "payments-config", "at": at(5), "spec": {"timeout": "1s"}},
    ]))


async def planes(tmp_path, *, grafana_server_override=None):
    scenario = write_world(tmp_path / "w")
    _objects(scenario)
    world = World.load(scenario)

    def make(mcp: bool):
        up = build_upstreams(world, timeout_delay=0.2)
        kwargs = {}
        if mcp:
            kwargs = {
                "grafana": McpServerConfig(name="grafana", transport="memory", tools=GRAFANA_TOOLS,
                                           server=grafana_server_override or grafana_server(world)),
                "grafana_options": GrafanaOptions(),
                "kubernetes": McpServerConfig(name="kubernetes", transport="memory", tools=KUBERNETES_TOOLS,
                                              server=kubernetes_server(world)),
            }
        return build_data_plane(base_urls=up.base_urls, repos=repo_map(world), transports=asgi_transports(up),
                                timeout=0.05, store_dir=tmp_path / "s", **kwargs)

    native, via_mcp = make(False), make(True)
    await via_mcp.open()
    return native, via_mcp


async def both(native, via_mcp, attr, method, *args, **kwargs):
    a = await getattr(getattr(native, attr), method)(*args, **kwargs)
    b = await getattr(getattr(via_mcp, attr), method)(*args, **kwargs)
    return a, b


async def test_metric_and_log_queries_match_the_native_path(tmp_path):
    native, via_mcp = await planes(tmp_path)
    try:
        a, b = await both(native, via_mcp, "metrics", "query_metric", "payments-api", "db_pool_in_use", **WINDOW)
        assert b.status == ToolStatus.OK and b.evidence.summary == a.evidence.summary
        assert b.evidence.id == a.evidence.id  # same query, same records
        a, b = await both(native, via_mcp, "metrics", "list_metrics", "payments-api")
        assert b.evidence.summary == a.evidence.summary
        a, b = await both(native, via_mcp, "logs", "query_logs", "payments-api", level="error", limit=100, **WINDOW)
        assert b.evidence.summary == a.evidence.summary and "x40" in b.evidence.summary
        a, b = await both(native, via_mcp, "logs", "query_logs", "payments-api", contains="no such text", **WINDOW)
        assert a.status == b.status == ToolStatus.NO_DATA
        quoted = await via_mcp.logs.query_logs("payments-api", contains='overflow 0 "reached', **WINDOW)
        assert quoted.status == ToolStatus.NO_DATA  # quotes are escaped, not a broken query
        _, b = await both(native, via_mcp, "metrics", "query_metric", "payments-api", "no_such_metric", **WINDOW)
        assert b.status == ToolStatus.NO_DATA
    finally:
        await native.aclose()
        await via_mcp.aclose()


async def test_scans_are_pushed_down_and_rank_the_same(tmp_path):
    native, via_mcp = await planes(tmp_path)
    try:
        a, b = await both(native, via_mcp, "metrics", "scan_metrics", pivot=at(12), **WIDE)
        assert b.evidence.summary == a.evidence.summary
        assert "payments-api db_pool_in_use" in b.evidence.summary.splitlines()[1]
        a, b = await both(native, via_mcp, "logs", "scan_errors", pivot=at(12), **WIDE)
        assert b.evidence.summary == a.evidence.summary
        assert b.evidence.summary.splitlines()[1].startswith("  payments-api: 0 -> 40; most common after: PoolTimeout")
    finally:
        await native.aclose()
        await via_mcp.aclose()


async def test_traces_through_tempo_tools(tmp_path):
    native, via_mcp = await planes(tmp_path)
    try:
        a, b = await both(native, via_mcp, "traces", "search_traces", "payments-api", **WINDOW)
        assert a.evidence.summary.splitlines()[0] == b.evidence.summary.splitlines()[0]  # counts and percentiles
        assert "operations: POST /charge x10" in b.evidence.summary
        assert "common attributes (from 3 sampled traces): wait=pool.acquire x3" in b.evidence.summary
        _, ok_only = await both(native, via_mcp, "traces", "search_traces", "payments-api", status="ok", **WINDOW)
        assert ok_only.status == ToolStatus.NO_DATA
    finally:
        await native.aclose()
        await via_mcp.aclose()


async def test_kubernetes_through_the_kubernetes_mcp_server(tmp_path):
    _, via_mcp = await planes(tmp_path)
    k = via_mcp.kubernetes
    try:
        obj = await k.describe_object("Deployment", "payments-api")
        assert "containers[app].env.DB_POOL_SIZE: 10" in obj.evidence.summary
        cm = await k.describe_object("configmap", "payments-config")
        assert "timeout: 1s" in cm.evidence.summary
        assert (await k.describe_object("Deployment", "nope")).status == ToolStatus.NO_DATA
        secret = await k.describe_object("Secret", "payments-db")
        assert secret.status == ToolStatus.ERROR and "not readable" in secret.error
        changes = await k.object_changes(**WIDE)
        assert changes.status == ToolStatus.PARTIAL and changes.evidence.completeness == Completeness.PARTIAL
        assert "Deployment/payments-api rollout to revision 2" in changes.evidence.summary
        assert "- spec.containers[app].env.DB_POOL_SIZE: 50" in changes.evidence.summary
        assert "payments-config" not in changes.evidence.summary  # no history for ConfigMaps, and it says so
        assert "ConfigMaps" in changes.evidence.summary
        cm_changes = await k.object_changes(kind="ConfigMap", **WIDE)
        assert cm_changes.status == ToolStatus.ERROR and cm_changes.error_kind == ErrorKind.INVALID_REQUEST
    finally:
        await via_mcp.aclose()


async def test_model_input_cannot_change_the_query(tmp_path):
    from incident_investigator.infrastructure.connectors.mcp import queries as q

    hostile = 'payments-api"} or vector(1) #'
    assert q.metric_selector("up", "service", hostile) == 'up{service="payments-api\\"} or vector(1) #"}'
    assert q.log_selector("service", "a", "level", "error", 'x" |~ ".*') == \
        '{service="a", level=~"(?i)error"} |= "x\\" |~ \\".*"'
    assert q.trace_search("resource.service.name", 'a" || true', None, None).startswith(
        '{resource.service.name="a\\" || true"}')
    native, via_mcp = await planes(tmp_path)
    try:
        r = await via_mcp.metrics.query_metric(hostile, "db_pool_in_use", **WINDOW)
        assert r.status != ToolStatus.OK
    finally:
        await native.aclose()
        await via_mcp.aclose()


async def test_server_errors_are_retried_then_reported(tmp_path):
    from mcp.server.mcpserver import MCPServer
    from mcp_types import CallToolResult, TextContent

    calls = {"n": 0}
    flaky = MCPServer("flaky")

    @flaky.tool(structured_output=False)
    def query_prometheus(datasourceUid: str, expr: str, queryType: str = "range", startTime: str | None = None,
                         endTime: str | None = None, stepSeconds: int | None = None) -> CallToolResult:
        calls["n"] += 1
        return CallToolResult(content=[TextContent(type="text", text="query returned status 503: unavailable")],
                              is_error=True)

    @flaky.tool(structured_output=False)
    def list_datasources(type: str | None = None, limit: int = 50) -> CallToolResult:
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(
            {"datasources": [{"uid": "p1", "type": "prometheus"}]}))])

    _, via_mcp = await planes(tmp_path, grafana_server_override=flaky)
    try:
        r = await via_mcp.metrics.query_metric("payments-api", "db_pool_in_use", **WINDOW)
        assert r.status == ToolStatus.ERROR and r.error_kind == ErrorKind.UNAVAILABLE
        assert calls["n"] == 3 and r.attempts == 3
    finally:
        await via_mcp.aclose()


def test_error_classification():
    assert isinstance(classify("query returned status 429"), TransientError)
    assert classify("Post: context deadline exceeded").kind == ErrorKind.TIMEOUT
    assert classify("querying Prometheus: query returned status 400: parse error").kind == ErrorKind.INVALID_REQUEST
    assert isinstance(classify('deployments.apps "x" not found'), PermanentError)


def test_fakes_match_the_recorded_server_tool_contracts():
    """Every tool the connectors call exists on the real servers (recorded tools/list), with the parameters the
    connectors send; the fakes expose the same names and required parameters."""
    import asyncio

    from mcp import Client

    world = World.model_validate({"incident": {
        "id": "X", "title": "t", "description": "d", "severity": "SEV3", "declared_at": "2026-01-01T00:00:00Z",
        "impact_started_at": "2026-01-01T00:00:00Z"}, "context": {"services": []}})
    for recording, allow, server in (("grafana_tools_2.6.0.json", GRAFANA_TOOLS, grafana_server(world)),
                                     ("kubernetes_tools_v0.2.0.json", KUBERNETES_TOOLS, kubernetes_server(world))):
        real = json.loads((FIXTURES / recording).read_text())
        assert allow <= set(real["all_tool_names"]), allow - set(real["all_tool_names"])

        async def listed():
            async with Client(server) as c:
                return {t.name: t.input_schema for t in (await c.list_tools()).tools}

        fake = asyncio.run(listed())
        for name in allow:
            real_schema = real["tools"][name]
            assert name in fake, name
            assert set(real_schema.get("required", [])) == set(fake[name].get("required", [])), name
            assert set(fake[name]["properties"]) <= set(real_schema["properties"]), name
        # Read-only: the recorded servers expose no tool that writes.
        writes = [n for n in real["all_tool_names"]
                  if n.startswith(("create_", "update_", "delete_", "patch_")) or n.endswith(("_delete", "_exec",
                                                                                             "_run", "_create_or_update"))]
        assert writes == [], writes


@pytest.mark.parametrize("name", ["grafana_samples_2.6.0.json"])
def test_connectors_parse_recorded_real_responses(name):
    """Real response shapes recorded from mcp-grafana 2.6.0 parse the way the connectors expect."""
    samples = json.loads((FIXTURES / name).read_text())["samples"]
    by_tool = {}
    for s in samples:
        by_tool.setdefault(s["tool"], []).append(s["result"])
    prom = by_tool["query_prometheus"]
    assert prom[0]["structured"]["data"][0]["values"]          # range: matrix rows
    assert "value" in prom[1]["structured"]["data"][0]          # instant: vector rows
    assert prom[2]["structured"]["data"] == []                  # no data: empty list plus hints
    assert prom[3]["isError"]                                   # bad query: isError
    loki = by_tool["query_loki_logs"]
    assert loki[0]["text_json"]["data"]["resultType"] == "streams" and "resultsTruncated" in loki[0]["text_json"]["metadata"]
    assert loki[2]["text_json"]["data"]["resultType"] == "vector"
    tempo = by_tool["search_tempo_traces"][0]["text_json"]["traces"][0]
    assert {"traceID", "spanSets"} <= set(tempo) and "durationMs" in tempo["spanSets"][0]["spans"][0]
    trace = by_tool["get_tempo_trace"][0]["structured"]
    assert {"id", "serviceName", "attributes", "status"} <= set(trace["spans"][0])
