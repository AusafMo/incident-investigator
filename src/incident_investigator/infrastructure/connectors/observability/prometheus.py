"""Prometheus metrics over its HTTP API. Agents pass structured inputs; the connector writes the PromQL."""

from datetime import UTC, datetime
from statistics import fmean

from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector, hhmm, spans_days


def _largest_shift(points: list[tuple[datetime, float]]) -> tuple[datetime, float, float] | None:
    """The split point where the mean changes most, as (time, mean before, mean after)."""
    if len(points) < 4:
        return None
    values = [v for _, v in points]
    best = None
    for k in range(2, len(values) - 1):
        before, after = fmean(values[:k]), fmean(values[k:])
        gap = abs(after - before)
        if best is None or gap > best[0]:
            best = (gap, points[k][0], before, after)
    if best is None or best[0] < 1e-9:
        return None
    return best[1], best[2], best[3]


def summarise_series(name: str, labels: dict[str, str], points: list[tuple[datetime, float]]) -> str:
    values = [v for _, v in points]
    dated = spans_days(points[0][0], points[-1][0])
    sel = ",".join(f"{k}={v}" for k, v in sorted(labels.items()) if k != "__name__")
    line = (f"{name}{{{sel}}} {hhmm(points[0][0], with_date=dated)} to {hhmm(points[-1][0], with_date=dated)} n={len(values)} "
            f"min={min(values):g} max={max(values):g} mean={fmean(values):.4g} last={values[-1]:g}")
    shift = _largest_shift(points)
    if shift and abs(shift[2] - shift[1]) > 0.2 * max(abs(shift[1]), 1e-9):
        line += f"; shift at {hhmm(shift[0], with_date=dated)} from ~{shift[1]:.4g} to ~{shift[2]:.4g}"
    return line


class PrometheusConnector(Connector):
    name = "prometheus"
    category = "observability/metrics"
    kind = SourceKind.METRICS
    tags = ("metrics", "latency", "saturation", "errors", "traffic")

    async def query_metric(self, service: str, metric: str, start: str, end: str, step_seconds: int = 60) -> ToolResult:
        args = {"service": service, "metric": metric, "start": start, "end": end, "step_seconds": step_seconds}

        async def fetch() -> Evidence | None:
            promql = f'{metric}{{service="{service}"}}'
            body, _ = await self.get_json("query_metric", "/api/v1/query_range",
                                          {"query": promql, "start": start, "end": end, "step": f"{step_seconds}s"})
            result = body.get("data", {}).get("result", [])
            if not result:
                return None
            lines, records = [], []
            for series in result:
                points = [(datetime.fromtimestamp(float(t), UTC), float(v)) for t, v in series["values"]]
                lines.append(summarise_series(metric, series["metric"], points))
                records.append({"labels": series["metric"], "points": [[p[0].isoformat(), p[1]] for p in points]})
            partial = bool(body.get("warnings"))
            if partial:
                lines.append("WARNING: " + "; ".join(body["warnings"]))
            return self.evidence(query={"promql": promql, "start": start, "end": end}, summary="\n".join(lines),
                                 records=records, completeness=Completeness.PARTIAL if partial else Completeness.COMPLETE)

        return await self.run("query_metric", args, fetch)

    async def list_metrics(self, service: str) -> ToolResult:
        args = {"service": service}

        async def fetch() -> Evidence | None:
            body, _ = await self.get_json("list_metrics", "/api/v1/series", {"match[]": f'{{service="{service}"}}'})
            names = sorted({s["__name__"] for s in body.get("data", [])})
            if not names:
                return None
            return self.evidence(query={"series": service}, summary=f"metrics for {service}: " + ", ".join(names),
                                 records=names)

        return await self.run("list_metrics", args, fetch)
