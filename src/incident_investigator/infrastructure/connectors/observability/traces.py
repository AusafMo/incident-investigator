"""Distributed traces. Fixture-backed (Tempo/Jaeger-shaped data behind the same connector interface)."""

from collections import Counter
from statistics import quantiles

from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector


class TracesConnector(Connector):
    name = "traces"
    category = "observability/traces"
    kind = SourceKind.TRACES
    tags = ("traces", "latency", "dependencies", "spans")

    async def search_traces(self, service: str, start: str, end: str, status: str | None = None,
                            operation: str | None = None) -> ToolResult:
        args = {"service": service, "start": start, "end": end, "status": status, "operation": operation}

        async def fetch() -> Evidence | None:
            params = {k: v for k, v in args.items() if v is not None}
            body, _ = await self.get_json("search_traces", "/traces/search", params)
            spans = body.get("spans", [])
            if not spans:
                return None
            return self.spans_evidence(spans, query=params, coverage=float(body.get("coverage", 1.0)))

        return await self.run("search_traces", args, fetch)

    def spans_evidence(self, spans: list[dict], *, query: dict, coverage: float = 1.0,
                       note: str | None = None, attributes_from: str | None = None) -> Evidence:
        """Counts, errors, p50/p99, top operations and attributes over spans; shared by every backend."""
        durations = sorted(s["duration_ms"] for s in spans)
        p50, p99 = (quantiles(durations, n=100)[49], quantiles(durations, n=100)[98]) if len(durations) > 1 \
            else (durations[0], durations[0])
        errors = sum(1 for s in spans if s["status"] == "error")
        ops = Counter(s["operation"] for s in spans).most_common(4)
        attrs = Counter(f"{k}={v}" for s in spans for k, v in s.get("attributes", {}).items()).most_common(5)
        lines = [f"{len(spans)} spans, {errors} errors, p50={p50:.0f}ms p99={p99:.0f}ms",
                 "operations: " + ", ".join(f"{o} x{n}" for o, n in ops)]
        if attrs:
            label = f"common attributes (from {attributes_from})" if attributes_from else "common attributes"
            lines.append(f"{label}: " + ", ".join(f"{a} x{n}" for a, n in attrs))
        if coverage < 1.0:
            lines.append(f"WARNING: partial result, {int(coverage * 100)}% of spans returned")
        if note:
            lines.append(note)
        partial = coverage < 1.0 or note is not None
        return self.evidence(query=query, summary="\n".join(lines), records=spans[:30],
                             completeness=Completeness.PARTIAL if partial else Completeness.COMPLETE)
