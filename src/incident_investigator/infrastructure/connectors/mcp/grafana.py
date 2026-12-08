"""Metrics, logs and traces through the official Grafana MCP server (grafana/mcp-grafana).

The agent-facing tools are unchanged (same names, inputs and evidence envelopes); only the backend differs.
Agents never write PromQL, LogQL or TraceQL: these connectors build it from structured inputs, and push the
fleet-wide scans down into the query (one value per series or per service instead of every raw point).

Server tools used (all read-only): query_prometheus, list_prometheus_label_values, query_loki_logs,
search_tempo_traces, get_tempo_trace, list_datasources.
"""

import asyncio
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from incident_investigator.domain.evidence import Completeness, ErrorKind, Evidence, ToolResult
from incident_investigator.infrastructure.catalog import EMPTY, Catalog
from incident_investigator.infrastructure.connectors.base import PermanentError, _no_events
from incident_investigator.infrastructure.connectors.mcp import queries as q
from incident_investigator.infrastructure.connectors.mcp.session import McpBacked, McpSource
from incident_investigator.infrastructure.connectors.observability.loki import LokiConnector, summarise_lines, template
from incident_investigator.infrastructure.connectors.observability.prometheus import (
    PrometheusConnector,
    summarise_series,
)
from incident_investigator.infrastructure.connectors.observability.traces import TracesConnector

GRAFANA_TOOLS = frozenset({"query_prometheus", "list_prometheus_label_values", "query_loki_logs",
                           "search_tempo_traces", "get_tempo_trace", "list_datasources",
                           # GET-only under --disable-write; used once per run to check the identity is read-only.
                           "grafana_api_request"})


@dataclass
class GrafanaOptions:
    """How the connectors address the data behind Grafana. Datasource UIDs left unset are discovered once
    (the first datasource of the type)."""

    prometheus_uid: str | None = None
    loki_uid: str | None = None
    tempo_uid: str | None = None
    service_label: str = "service"          # Prometheus and Loki label naming the service
    level_label: str = "level"              # Loki label holding the log level
    trace_service_attribute: str = "resource.service.name"
    max_log_lines: int = 100                # mcp-grafana's --max-loki-log-limit (its default is 100)
    trace_limit: int = 100
    max_series: int = 5000


class _Datasources:
    """Datasource UIDs, discovered once per run when not configured."""

    def __init__(self, source: McpSource, options: GrafanaOptions) -> None:
        self.source = source
        self.uids = {"prometheus": options.prometheus_uid, "loki": options.loki_uid, "tempo": options.tempo_uid}
        self.lock = asyncio.Lock()

    async def uid(self, kind: str) -> str:
        async with self.lock:
            if self.uids[kind] is None:
                body = await self.source.call("list_datasources", {"type": kind, "limit": 10})
                found = (body or {}).get("datasources") or [] if isinstance(body, dict) else []
                if not found:
                    raise PermanentError(ErrorKind.UNAVAILABLE, f"Grafana has no {kind} datasource")
                self.uids[kind] = found[0]["uid"]
            return self.uids[kind]


class _GrafanaBase(McpBacked):
    def _setup(self, source: McpSource, datasources: _Datasources, options: GrafanaOptions,
               catalog: Catalog) -> None:
        self.source = source
        self.datasources = datasources
        self.options = options
        self.catalog = catalog

    def _times(self, *values: str) -> list[str]:
        try:
            return [q.rfc3339(q.parse_ts(v).astimezone(UTC)) for v in values]
        except ValueError as exc:
            raise PermanentError(ErrorKind.INVALID_REQUEST, f"times must be UTC ISO-8601, got {values}") from exc


def _connector_kwargs(breakers, attempts, on_event) -> dict[str, Any]:
    return {"breakers": breakers, "attempts": attempts, "on_event": on_event}


class GrafanaMetricsConnector(_GrafanaBase, PrometheusConnector):
    name = "mcp-grafana/prometheus"

    def __init__(self, source: McpSource, breakers, *, datasources: _Datasources, options: GrafanaOptions,
                 catalog: Catalog = EMPTY, attempts: int = 3, on_event=_no_events) -> None:
        PrometheusConnector.__init__(self, None, **_connector_kwargs(breakers, attempts, on_event))
        self._setup(source, datasources, options, catalog)
        self.service_label = options.service_label

    def _from_source(self, labels: dict[str, str]) -> dict[str, str]:
        if self.service_label in labels:
            labels = {**labels, self.service_label: self.catalog.from_source("metrics", labels[self.service_label])}
        return labels

    async def query_metric(self, service: str, metric: str, start: str, end: str, step_seconds: int = 60) -> ToolResult:
        start, end = self.settle(start, end)
        args = {"service": service, "metric": metric, "start": start, "end": end, "step_seconds": step_seconds}

        async def fetch() -> Evidence | None:
            promql = q.metric_selector(metric, self.service_label, self.catalog.to_source("metrics", service))
            t0, t1 = self._times(start, end)
            body = await self.mcp_call("query_metric", "query_prometheus", {
                "datasourceUid": await self.datasources.uid("prometheus"), "expr": promql, "queryType": "range",
                "startTime": t0, "endTime": t1, "stepSeconds": step_seconds})
            result = body.get("data") or [] if isinstance(body, dict) else []
            if not result:
                return None
            lines, records = [], []
            for series in result:
                labels = self._from_source(series["metric"])
                points = [(datetime.fromtimestamp(float(t), UTC), float(v)) for t, v in series["values"]]
                lines.append(summarise_series(metric, labels, points))
                records.append({"labels": labels, "points": [[p[0].isoformat(), p[1]] for p in points]})
            warnings = body.get("warnings") or []
            if warnings:
                lines.append("WARNING: " + "; ".join(warnings))
            return self.evidence(query={"promql": promql, "start": start, "end": end}, summary="\n".join(lines),
                                 records=records, completeness=Completeness.PARTIAL if warnings else Completeness.COMPLETE)

        return await self.run("query_metric", args, fetch)

    async def list_metrics(self, service: str) -> ToolResult:
        args = {"service": service}

        async def fetch() -> Evidence | None:
            body = await self.mcp_call("list_metrics", "list_prometheus_label_values", {
                "datasourceUid": await self.datasources.uid("prometheus"), "labelName": "__name__",
                "matches": [q.series_match(self.service_label, self.catalog.to_source("metrics", service))],
                "limit": 1000})
            names = sorted(set(body)) if isinstance(body, list) else []
            if not names:
                return None
            return self.evidence(query={"series": service}, summary=f"metrics for {service}: " + ", ".join(names),
                                 records=names)

        return await self.run("list_metrics", args, fetch)

    async def scan_metrics(self, start: str, end: str, pivot: str, limit: int = 12) -> ToolResult:
        """Two instant queries: each series' mean before and after the pivot, computed by Prometheus."""
        start, end, pivot = self.settle(start, end, pivot)
        args = {"start": start, "end": end, "pivot": pivot}

        async def fetch() -> Evidence | None:
            uid = await self.datasources.uid("prometheus")
            (before_at, before_s), (after_at, after_s) = q.scan_windows(start, end, pivot)

            async def means(at: datetime, seconds: int) -> dict[tuple, tuple[dict[str, str], float]]:
                body = await self.mcp_call("scan_metrics", "query_prometheus", {
                    "datasourceUid": uid, "expr": q.window_mean(self.service_label, seconds), "queryType": "instant",
                    "endTime": q.rfc3339(at)})
                out = {}
                for row in (body.get("data") or [] if isinstance(body, dict) else []):
                    labels = dict(row["metric"])
                    labels["__name__"] = labels.pop(q.METRIC_LABEL, "?")
                    labels = self._from_source(labels)
                    out[tuple(sorted(labels.items()))] = (labels, float(row["value"][1]))
                return out

            before, after = await means(before_at, before_s), await means(after_at, after_s)
            rows = [(labels, before[key][1], a) for key, (labels, a) in after.items() if key in before]
            note = None
            if max(len(before), len(after)) >= self.options.max_series:
                note = f"WARNING: {max(len(before), len(after))} series matched; the scan may be incomplete"
            return self.scan_evidence(rows, start=start, end=end, pivot=pivot, limit=limit, note=note)

        return await self.run("scan_metrics", args, fetch)


class GrafanaLogsConnector(_GrafanaBase, LokiConnector):
    name = "mcp-grafana/loki"

    def __init__(self, source: McpSource, breakers, *, datasources: _Datasources, options: GrafanaOptions,
                 catalog: Catalog = EMPTY, attempts: int = 3, on_event=_no_events) -> None:
        LokiConnector.__init__(self, None, **_connector_kwargs(breakers, attempts, on_event))
        self._setup(source, datasources, options, catalog)

    async def _streams(self, tool: str, logql: str, start: str, end: str, limit: int) -> dict[str, Any]:
        body = await self.mcp_call(tool, "query_loki_logs", {
            "datasourceUid": await self.datasources.uid("loki"), "logql": logql, "startRfc3339": start,
            "endRfc3339": end, "limit": limit, "format": "loki", "direction": "backward"})
        return body if isinstance(body, dict) else {}

    async def query_logs(self, service: str, start: str, end: str, level: str | None = None,
                         contains: str | None = None, limit: int = 300) -> ToolResult:
        start, end = self.settle(start, end)
        args = {"service": service, "start": start, "end": end, "level": level, "contains": contains, "limit": limit}

        async def fetch() -> Evidence | None:
            o = self.options
            logql = q.log_selector(o.service_label, self.catalog.to_source("logs", service), o.level_label, level,
                                   contains)
            t0, t1 = self._times(start, end)
            effective = min(limit, o.max_log_lines)
            body = await self._streams("query_logs", logql, t0, t1, effective)
            lines = [(datetime.fromtimestamp(int(ts) / 1e9, UTC), _levelled(stream["stream"], o.level_label), msg)
                     for stream in body.get("data", {}).get("result", []) for ts, msg in stream["values"]]
            if not lines:
                return None
            lines.sort(key=lambda x: x[0])
            summary = summarise_lines(lines, effective)
            warnings = list(body.get("warnings") or [])
            if effective < limit and (body.get("metadata") or {}).get("resultsTruncated"):
                warnings.append(f"the MCP server returns at most {effective} lines per query; newest lines shown")
            if warnings:
                summary += "\nWARNING: " + "; ".join(warnings)
            records = [{"ts": ts.isoformat(), "level": labels.get("level"), "message": msg} for ts, labels, msg in lines[:50]]
            return self.evidence(query={"logql": logql, "start": start, "end": end}, summary=summary, records=records,
                                 completeness=Completeness.PARTIAL if warnings else Completeness.COMPLETE)

        return await self.run("query_logs", args, fetch)

    async def scan_errors(self, start: str, end: str, pivot: str, limit: int = 10) -> ToolResult:
        """Loki counts WARN/ERROR lines per service on each side of the pivot; then a sample of the newest lines
        of the top services gives each one's most common message."""
        start, end, pivot = self.settle(start, end, pivot)
        args = {"start": start, "end": end, "pivot": pivot}

        async def fetch() -> Evidence | None:
            o = self.options
            uid = await self.datasources.uid("loki")
            (before_at, before_s), (after_at, after_s) = q.scan_windows(start, end, pivot)
            warnings: list[str] = []

            async def counts_at(at: datetime, seconds: int) -> dict[str, int]:
                body = await self.mcp_call("scan_errors", "query_loki_logs", {
                    "datasourceUid": uid, "logql": q.error_counts(o.service_label, o.level_label, seconds),
                    "queryType": "instant", "endRfc3339": q.rfc3339(at), "format": "loki"})
                body = body if isinstance(body, dict) else {}
                warnings.extend(body.get("warnings") or [])
                return {self.catalog.from_source("logs", r["metric"].get(o.service_label, "?")): int(float(r["value"][1]))
                        for r in body.get("data", {}).get("result", [])}

            before, after = await counts_at(before_at, before_s), await counts_at(after_at, after_s)
            counts = {svc: [before.get(svc, 0), after.get(svc, 0)] for svc in set(before) | set(after)}
            ranked = sorted(counts.items(), key=lambda kv: (-(kv[1][1] - kv[1][0]), -kv[1][1], kv[0]))[:limit]
            t_pivot, t_end = self._times(pivot, end)

            async def sample(svc: str) -> tuple[str, Counter]:
                body = await self._streams("scan_errors", q.error_sample(o.service_label,
                                           self.catalog.to_source("logs", svc), o.level_label),
                                           t_pivot, t_end, o.max_log_lines)
                return svc, Counter(template(msg) for s in body.get("data", {}).get("result", []) for _, msg in s["values"])

            samples = dict(await asyncio.gather(*(sample(svc) for svc, (_, a) in ranked if a > 0)))
            return self.error_scan_evidence(counts, samples, start=start, end=end, pivot=pivot, limit=limit,
                                            warnings=sorted(set(warnings)))

        return await self.run("scan_errors", args, fetch)


def _levelled(stream: dict[str, str], level_label: str) -> dict[str, str]:
    """Stream labels with the level under `level` (upper case), whatever label the source stores it in."""
    if level_label in stream:
        return {**stream, "level": str(stream[level_label]).upper()}
    return stream


class GrafanaTracesConnector(_GrafanaBase, TracesConnector):
    name = "mcp-grafana/tempo"
    # Traces whose full span attributes are fetched to report common attributes.
    attribute_samples = 3

    def __init__(self, source: McpSource, breakers, *, datasources: _Datasources, options: GrafanaOptions,
                 catalog: Catalog = EMPTY, attempts: int = 3, on_event=_no_events) -> None:
        TracesConnector.__init__(self, None, **_connector_kwargs(breakers, attempts, on_event))
        self._setup(source, datasources, options, catalog)

    async def search_traces(self, service: str, start: str, end: str, status: str | None = None,
                            operation: str | None = None) -> ToolResult:
        start, end = self.settle(start, end)
        args = {"service": service, "start": start, "end": end, "status": status, "operation": operation}

        async def fetch() -> Evidence | None:
            o = self.options
            uid = await self.datasources.uid("tempo")
            name = self.catalog.to_source("traces", service)
            traceql = q.trace_search(o.trace_service_attribute, name, status, operation)
            t0, t1 = self._times(start, end)
            body = await self.mcp_call("search_traces", "search_tempo_traces", {
                "datasourceUid": uid, "query": traceql, "start": t0, "end": t1, "limit": o.trace_limit, "spss": 20})
            traces = (body.get("traces") or []) if isinstance(body, dict) else []
            spans = []
            for tr in traces:
                for span_set in tr.get("spanSets") or []:
                    for sp in span_set.get("spans") or []:
                        attrs = sp.get("attributes") or {}
                        spans.append({"trace_id": tr.get("traceID"), "span_id": sp.get("spanID"),
                                      "operation": sp.get("name") or tr.get("rootTraceName", "?"),
                                      "duration_ms": float(sp.get("durationMs") or 0),
                                      "status": "error" if attrs.get("status") == "error" else "ok", "attributes": {}})
            if not spans:
                return None
            # Full attributes come from a few whole traces, errors first.
            picked = sorted({s["trace_id"] for s in spans},
                            key=lambda t: (not any(s["status"] == "error" for s in spans if s["trace_id"] == t), t))
            picked = picked[:self.attribute_samples]
            by_id = {s["span_id"]: s for s in spans}
            for trace_id in picked:
                full = await self.mcp_call("search_traces", "get_tempo_trace",
                                           {"datasourceUid": uid, "trace_id": trace_id, "start": t0, "end": t1})
                for sp in (full.get("spans") or []) if isinstance(full, dict) else []:
                    if sp.get("id") in by_id and sp.get("serviceName", name) == name:
                        by_id[sp["id"]]["attributes"] = {k: str(v) for k, v in (sp.get("attributes") or {}).items()
                                                         if not k.startswith(("resource.", "scope."))}
            note = (f"WARNING: the search returned its limit of {o.trace_limit} traces; counts cover those only"
                    if len(traces) >= o.trace_limit else None)
            return self.spans_evidence(spans, query={"traceql": traceql, "start": start, "end": end}, note=note,
                                       attributes_from=f"{len(picked)} sampled traces")

        return await self.run("search_traces", args, fetch)
