"""In-process MCP servers that stand in for the official Grafana and Kubernetes MCP servers, backed by a world.

Built with the official `mcp` Python SDK (MCPServer). Tool names, parameter names and result shapes follow
recordings of grafana/mcp-grafana 2.6.0 and kubernetes-mcp-server v0.2.0 (tests/fixtures/mcp/). Like the
simulated HTTP upstreams, each fake answers exactly the query shapes the connectors send
(infrastructure/connectors/mcp/queries.py) and returns an error for anything else, so the offline tests
exercise the real MCP code path without a PromQL or LogQL engine.
"""

import json
import re
from datetime import UTC, datetime, timedelta
from statistics import fmean
from typing import Any

import yaml
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent

from incident_investigator.infrastructure.connectors.mcp import queries as q
from incident_investigator.simulation.upstreams import _LOG_FILTER, _SELECTOR, _matchers, parse_time
from incident_investigator.simulation.world import World


def _text(value: Any) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(value))])


def _both(value: Any, text: Any | None = None) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(value if text is None else text))],
                          structured_content=value)


def _error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)


def _ts(value: str | None, default: datetime) -> datetime:
    return parse_time(value) if value else default


VIEWER_PERMISSIONS = {"datasources:query": ["datasources:*"], "datasources:read": ["datasources:*"],
                      "dashboards:read": ["dashboards:*"], "folders:read": ["folders:*"]}


def grafana_server(world: World, *, uids: dict[str, str] | None = None, max_log_lines: int = 100,
                   permissions: dict[str, list[str]] | None = None) -> MCPServer:
    """A stand-in for grafana/mcp-grafana run with --disable-write, serving the world's metrics, logs and spans.
    `permissions` is what the identity behind it holds (a Viewer by default)."""
    permissions = VIEWER_PERMISSIONS if permissions is None else permissions
    uids = uids or {"prometheus": "prometheus", "loki": "loki", "tempo": "tempo"}
    server = MCPServer("grafana-fake")
    end_of_world = max([p[0] for s in world.series for p in s.points] + [line.ts for line in world.logs] +
                       [s.ts for s in world.spans] + [world.incident.declared_at])

    def check(uid: str, kind: str) -> str | None:
        return None if uid == uids[kind] else f"datasource {uid} not found"

    def series_labels(s) -> dict[str, str]:
        return {"__name__": s.metric, **s.labels}

    @server.tool(structured_output=False)
    def grafana_api_request(endpoint: str, method: str = "GET", headers: dict[str, str] | None = None,
                            jq: str | None = None) -> CallToolResult:
        if method != "GET":
            return _error("only GET is allowed in read-only mode")
        if endpoint != "/api/access-control/user/permissions":
            return _error(f"GET {endpoint}: HTTP 404")
        return _text({"status": 200, "headers": {"Content-Type": ["application/json"]}, "data": permissions})

    @server.tool(structured_output=False)
    def list_datasources(type: str | None = None, name: str | None = None, limit: int = 50,
                         offset: int = 0) -> CallToolResult:
        items = [{"id": i + 1, "uid": uid, "name": kind.title(), "type": kind, "isDefault": kind == "prometheus"}
                 for i, (kind, uid) in enumerate(uids.items()) if type in (None, kind)]
        return _text({"datasources": items, "total": len(items), "hasMore": False})

    @server.tool(structured_output=False)
    def query_prometheus(datasourceUid: str, expr: str, queryType: str = "range", startTime: str | None = None,
                         endTime: str | None = None, stepSeconds: int | None = None,
                         projectName: str | None = None) -> CallToolResult:
        if err := check(datasourceUid, "prometheus"):
            return _error(err)
        t1 = _ts(endTime, end_of_world)
        if queryType == "instant":
            m = q.WINDOW_MEAN.match(expr)
            if not m:
                return _error(f"querying Prometheus instant: query returned status 400: unsupported query: {expr}")
            label, seconds = m.group(1), int(m.group(2))
            t0 = t1 - timedelta(seconds=seconds)
            data = []
            for s in world.series:
                if not s.labels.get(label):
                    continue
                values = [v for ts, v in s.points if t0 < ts <= t1]
                if values:
                    data.append({"metric": {**s.labels, q.METRIC_LABEL: s.metric},
                                 "value": [t1.timestamp(), f"{fmean(values):g}"]})
            return _both({"data": data})
        m = _SELECTOR.fullmatch(expr)
        if not m or not (m.group(1) or (m.group(2) or "").strip()):
            return _error(f"querying Prometheus range: query returned status 400: unsupported query: {expr}")
        try:
            match = _matchers(m.group(2))
        except ValueError as exc:
            return _error(f"querying Prometheus range: query returned status 400: {exc}")
        t0 = _ts(startTime, t1 - timedelta(hours=1))
        data = []
        for s in world.series:
            if (m.group(1) and s.metric != m.group(1)) or not match(series_labels(s)):
                continue
            points = [(ts, v) for ts, v in s.points if t0 <= ts <= t1]
            if points:
                data.append({"metric": series_labels(s), "values": [[ts.timestamp(), f"{v:g}"] for ts, v in points]})
        body: dict[str, Any] = {"data": data}
        if not data:
            body["hints"] = {"reason": "no_matching_series", "summary": "No series matched in this range."}
        return _both(body)

    @server.tool(structured_output=False)
    def list_prometheus_label_values(datasourceUid: str, labelName: str, matches: list[str] | None = None,
                                     limit: int = 100, startRfc3339: str | None = None,
                                     endRfc3339: str | None = None, projectName: str | None = None) -> CallToolResult:
        if err := check(datasourceUid, "prometheus"):
            return _error(err)
        selectors = []
        for match in matches or ["{}"]:
            m = _SELECTOR.fullmatch(match)
            if not m:
                return _error(f"unsupported match: {match}")
            selectors.append((m.group(1), _matchers(m.group(2))))
        values = sorted({series_labels(s).get(labelName) for s in world.series
                         if any(name in (None, s.metric) and fn(series_labels(s)) for name, fn in selectors)} - {None})
        return _text(values[:limit])

    def log_lines(selector: str, t0: datetime, t1: datetime):
        brace = selector.find("}")
        if not selector.strip().startswith("{") or brace < 0:
            raise ValueError(f"unsupported query (stream selector required): {selector}")
        match = _matchers(selector.strip()[1:brace])
        rest, filters, pos = selector[brace + 1:], [], 0
        while pos < len(rest.rstrip()):
            f = _LOG_FILTER.match(rest, pos)
            if not f:
                raise ValueError(f"unsupported pipeline stage near: {rest[pos:].strip()!r}")
            filters.append((f.group(1), q.unquote(f.group(2))))
            pos = f.end()
        for line in world.logs:
            if not (t0 <= line.ts <= t1) or not match({"service": line.service, "level": line.level, **line.labels}):
                continue
            if all((arg in line.message if op in ("|=", "!=") else bool(re.search(arg, line.message)))
                   == (op in ("|=", "|~")) for op, arg in filters):
                yield line

    @server.tool(structured_output=False)
    def query_loki_logs(datasourceUid: str, logql: str, startRfc3339: str | None = None,
                        endRfc3339: str | None = None, limit: int = 10, direction: str = "backward",
                        format: str = "full", queryType: str = "range", stepSeconds: int | None = None) -> CallToolResult:
        if err := check(datasourceUid, "loki"):
            return _error(err)
        t1 = _ts(endRfc3339, end_of_world)
        try:
            m = q.ERROR_COUNTS.match(logql)
            if m:
                if queryType != "instant":
                    return _error("only instant metric queries are supported")
                label, level_label, pattern, seconds = m.group(1), m.group(2), m.group(3), int(m.group(4))
                counts: dict[str, int] = {}
                for line in log_lines("{}", t1 - timedelta(seconds=seconds) + timedelta(microseconds=1), t1):
                    if re.fullmatch(pattern, {"service": line.service, "level": line.level, **line.labels}
                                    .get(level_label, "")):
                        svc = {"service": line.service, **line.labels}.get(label, "")
                        counts[svc] = counts.get(svc, 0) + 1
                return _text({"status": "success", "data": {"resultType": "vector", "result": [
                    {"metric": {label: svc}, "value": [t1.timestamp(), str(n)]} for svc, n in sorted(counts.items())]}})
            lines = sorted(log_lines(logql, _ts(startRfc3339, t1 - timedelta(hours=1)), t1),
                           key=lambda line: line.ts, reverse=direction == "backward")
        except ValueError as exc:
            return _error(f"querying Loki: status 400: {exc}")
        cap = min(limit, max_log_lines)
        kept = lines[:cap]
        streams: dict[tuple, list] = {}
        for line in kept:
            key = tuple(sorted({"service": line.service, "level": line.level, **line.labels}.items()))
            streams.setdefault(key, []).append([str(int(line.ts.timestamp() * 1e9)), line.message])
        return _text({"status": "success",
                      "data": {"resultType": "streams", "result": [{"stream": dict(k), "values": v}
                                                                   for k, v in streams.items()]},
                      "metadata": {"linesReturned": len(kept), "maxLinesAllowed": cap,
                                   "resultsTruncated": len(lines) > cap}})

    @server.tool(structured_output=False)
    def search_tempo_traces(datasourceUid: str, query: str, start: str | None = None, end: str | None = None,
                            limit: int = 20, spss: int = 3) -> CallToolResult:
        if err := check(datasourceUid, "tempo"):
            return _error(err)
        m = q.TRACE_SEARCH.match(query)
        if not m or m.group(1) != "resource.service.name":
            return _error(f"unsupported TraceQL: {query}")
        service, status, operation = q.unquote(m.group(2)), m.group(4), m.group(6)
        t1 = _ts(end, end_of_world)
        t0 = _ts(start, t1 - timedelta(hours=1))
        by_trace: dict[str, list] = {}
        for s in sorted(world.spans, key=lambda s: s.ts):
            if s.service == service and t0 <= s.ts <= t1 and (status is None or s.status == status) \
                    and (operation is None or s.operation == q.unquote(operation)):
                by_trace.setdefault(s.trace_id, []).append(s)
        traces = []
        for trace_id, spans in list(by_trace.items())[:limit]:
            root = spans[0]
            traces.append({"traceID": trace_id, "rootServiceName": root.service, "rootTraceName": root.operation,
                           "startTimeMs": int(root.ts.timestamp() * 1000), "durationMs": int(root.duration_ms),
                           "spanSets": [{"spans": [
                               {"spanID": s.span_id, "name": s.operation, "startTimeMs": int(s.ts.timestamp() * 1000),
                                "durationMs": s.duration_ms, "attributes": {"service.name": s.service,
                                                                            "status": s.status}}
                               for s in spans[:spss]]}]})
        return _text({"traces": traces})

    @server.tool(structured_output=False)
    def get_tempo_trace(datasourceUid: str, trace_id: str, start: str | None = None, end: str | None = None,
                        focus_span_id: str | None = None) -> CallToolResult:
        if err := check(datasourceUid, "tempo"):
            return _error(err)
        spans = [s for s in world.spans if s.trace_id == trace_id]
        if not spans:
            return _error(f"trace {trace_id} not found")
        return _both({"traceId": trace_id, "datasourceUid": datasourceUid, "spans": [
            {"id": s.span_id, "name": s.operation, "serviceName": s.service,
             "startTimeMs": s.ts.timestamp() * 1000, "durationMs": s.duration_ms, "status": s.status,
             "attributes": {**s.attributes, "resource.service.name": s.service}, "events": []} for s in spans]})

    return server


# --- Kubernetes --------------------------------------------------------------------------------------------
_API_VERSIONS = {"Deployment": "apps/v1", "ReplicaSet": "apps/v1", "StatefulSet": "apps/v1", "DaemonSet": "apps/v1",
                 "ConfigMap": "v1", "Service": "v1", "Pod": "v1", "ResourceQuota": "v1", "LimitRange": "v1",
                 "NetworkPolicy": "networking.k8s.io/v1", "Ingress": "networking.k8s.io/v1",
                 "HorizontalPodAutoscaler": "autoscaling/v2", "PodDisruptionBudget": "policy/v1"}


def _k8s_time(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def kubernetes_server(world: World, *, namespace: str = "default") -> MCPServer:
    """A stand-in for kubernetes-mcp-server with read_only = true and list_output = "yaml".

    The world records summarised object versions. Current objects are rendered as Kubernetes objects whose
    `spec` (or `data`, for ConfigMaps) is the latest version; each Deployment version becomes a ReplicaSet
    revision whose pod template is that version, which is what a cluster keeps as rollout history.
    """
    server = MCPServer("kubernetes-fake")
    versions: dict[tuple[str, str], list] = {}
    for o in sorted(world.objects, key=lambda o: o.at):
        versions.setdefault((o.kind, o.name), []).append(o)

    def render(kind: str, name: str, history: list) -> dict[str, Any]:
        latest = history[-1]
        obj: dict[str, Any] = {"apiVersion": _API_VERSIONS.get(kind, "v1"), "kind": kind,
                               "metadata": {"name": name, "namespace": namespace,
                                            "creationTimestamp": _k8s_time(history[0].at),
                                            "generation": len(history)}}
        obj["data" if kind == "ConfigMap" else "spec"] = latest.spec
        return obj

    def replica_sets() -> list[dict[str, Any]]:
        out = []
        for (kind, name), history in versions.items():
            if kind != "Deployment":
                continue
            for revision, v in enumerate(history, start=1):
                out.append({"apiVersion": "apps/v1", "kind": "ReplicaSet", "metadata": {
                    "name": f"{name}-{revision:08x}", "namespace": namespace, "creationTimestamp": _k8s_time(v.at),
                    "annotations": {"deployment.kubernetes.io/revision": str(revision)},
                    "ownerReferences": [{"apiVersion": "apps/v1", "kind": "Deployment", "name": name,
                                         "controller": True}]},
                    "spec": {"template": {"metadata": {"labels": {"app": name,
                                                                  "pod-template-hash": f"{revision:08x}"}},
                                          "spec": v.spec}}})
        return out

    @server.tool(structured_output=False)
    def resources_get(apiVersion: str, kind: str, name: str, namespace: str | None = None) -> CallToolResult:
        if kind == "Secret":
            return _error("resource not allowed: /v1, Kind=Secret")
        history = next((h for (k, n), h in versions.items() if k.lower() == kind.lower() and n == name), None)
        if history is None:
            return _error(f'{kind.lower()}s "{name}" not found')
        return CallToolResult(content=[TextContent(type="text", text=yaml.safe_dump(render(history[-1].kind, name,
                                                                                            history)))])

    @server.tool(structured_output=False)
    def resources_list(apiVersion: str, kind: str, namespace: str | None = None, labelSelector: str | None = None,
                       fieldSelector: str | None = None, limit: int | None = None) -> CallToolResult:
        if kind == "Secret":
            return _error("resource not allowed: /v1, Kind=Secret")
        if kind == "ReplicaSet":
            items = replica_sets()
        else:
            items = [render(k, n, h) for (k, n), h in versions.items() if k.lower() == kind.lower()]
        return CallToolResult(content=[TextContent(type="text", text=yaml.safe_dump(items))])

    @server.tool(structured_output=False)
    def events_list(namespace: str | None = None, fieldSelector: str | None = None,
                    limit: int | None = None) -> CallToolResult:
        return CallToolResult(content=[TextContent(type="text", text="[]\n")])

    return server
