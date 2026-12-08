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
    service_label = "service"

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

    async def scan_metrics(self, start: str, end: str, pivot: str, limit: int = 12) -> ToolResult:
        """Every series of every service, ranked by how far it moved after `pivot` (usually the impact start)."""
        args = {"start": start, "end": end, "pivot": pivot}

        async def fetch() -> Evidence | None:
            body, _ = await self.get_json("scan_metrics", "/api/v1/query_range",
                                          {"query": '{service=~".+"}', "start": start, "end": end, "step": "60s"})
            p = datetime.fromisoformat(pivot.replace("Z", "+00:00"))
            means = []
            for series in body.get("data", {}).get("result", []):
                pts = [(datetime.fromtimestamp(float(t), UTC), float(v)) for t, v in series["values"]]
                before = [v for t, v in pts if t < p]
                after = [v for t, v in pts if t >= p]
                if len(before) < 2 or len(after) < 2:
                    continue
                means.append((series["metric"], fmean(before), fmean(after)))
            return self.scan_evidence(means, start=start, end=end, pivot=pivot, limit=limit)

        return await self.run("scan_metrics", args, fetch)

    def scan_evidence(self, means: list[tuple[dict[str, str], float, float]], *, start: str, end: str, pivot: str,
                      limit: int, note: str | None = None) -> Evidence | None:
        """Rank (labels, mean before, mean after) per series by relative change; shared by every backend."""
        p = datetime.fromisoformat(pivot.replace("Z", "+00:00"))
        ranked = []
        for labels, b, a in means:
            change = (a - b) / max(abs(b), 1e-6) if abs(b) > 1e-9 else (float("inf") if a > 0 else 0.0)
            if abs(change) < 0.25:
                continue
            ranked.append((min(abs(change), 1e6), labels.get(self.service_label, "?"), labels.get("__name__"), b, a,
                           labels))
        if not ranked:
            return None
        ranked.sort(key=lambda r: (-r[0], r[1], r[2]))
        lines = [f"series that moved after {hhmm(p)} (mean before -> after), largest relative change first:"]
        for score, svc, metric, b, a, labels in ranked[:limit]:
            extra = ",".join(f"{k}={v}" for k, v in sorted(labels.items())
                             if k not in ("__name__", self.service_label))
            ratio = "new" if score >= 1e6 else f"x{a / b:.3g}" if b else "from 0"
            lines.append(f"  {svc} {metric}{'{' + extra + '}' if extra else ''}: {b:.4g} -> {a:.4g} ({ratio})")
        if len(ranked) > limit:
            lines.append(f"  ... {len(ranked) - limit} more series moved")
        if note:
            lines.append(note)
        return self.evidence(query={"scan": "metrics", "start": start, "end": end, "pivot": pivot},
                             summary="\n".join(lines),
                             records=[{"service": r[1], "metric": r[2], "before": r[3], "after": r[4]} for r in ranked[:limit]],
                             completeness=Completeness.PARTIAL if note else Completeness.COMPLETE)
