"""Loki logs over its HTTP API. Agents pass structured inputs; the connector writes the LogQL."""

import re
from collections import Counter
from datetime import UTC, datetime

from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector, hhmm, spans_days

_VOLATILE = re.compile(r"\b(?:[0-9a-f]{8,}|\d+(?:\.\d+)?)\b")


def template(message: str) -> str:
    """Collapse numbers and ids so repeated log lines group together."""
    return _VOLATILE.sub("<n>", message)[:200]


def summarise_lines(lines: list[tuple[datetime, dict[str, str], str]], limit: int) -> str:
    by_level = Counter(labels.get("level", "?") for _, labels, _ in lines)
    groups: dict[str, list[datetime]] = {}
    for ts, _, msg in lines:
        groups.setdefault(template(msg), []).append(ts)
    top = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:6]
    dated = spans_days(lines[0][0], lines[-1][0])
    out = [f"{len(lines)} lines (limit {limit}); by level: " + ", ".join(f"{k}={v}" for k, v in sorted(by_level.items()))]
    for tmpl, times in top:
        out.append(f"  x{len(times)} {hhmm(min(times), with_date=dated)} to {hhmm(max(times), with_date=dated)}  {tmpl}")
    return "\n".join(out)


class LokiConnector(Connector):
    name = "loki"
    category = "observability/logs"
    kind = SourceKind.LOGS
    tags = ("logs", "errors", "exceptions", "warnings")

    async def query_logs(self, service: str, start: str, end: str, level: str | None = None,
                         contains: str | None = None, limit: int = 300) -> ToolResult:
        args = {"service": service, "start": start, "end": end, "level": level, "contains": contains, "limit": limit}

        async def fetch() -> Evidence | None:
            selector = f'service="{service}"' + (f', level="{level.upper()}"' if level else "")
            logql = "{" + selector + "}" + (f' |= "{contains}"' if contains else "")
            body, _ = await self.get_json("query_logs", "/loki/api/v1/query_range",
                                          {"query": logql, "start": start, "end": end, "limit": limit})
            lines = [(datetime.fromtimestamp(int(ts) / 1e9, UTC), stream["stream"], msg)
                     for stream in body.get("data", {}).get("result", []) for ts, msg in stream["values"]]
            if not lines:
                return None
            lines.sort(key=lambda x: x[0])
            summary = summarise_lines(lines, limit)
            partial = bool(body.get("warnings"))
            if partial:
                summary += "\nWARNING: " + "; ".join(body["warnings"])
            records = [{"ts": ts.isoformat(), "level": labels.get("level"), "message": msg} for ts, labels, msg in lines[:50]]
            return self.evidence(query={"logql": logql, "start": start, "end": end}, summary=summary, records=records,
                                 completeness=Completeness.PARTIAL if partial else Completeness.COMPLETE)

        return await self.run("query_logs", args, fetch)

    async def scan_errors(self, start: str, end: str, pivot: str, limit: int = 10) -> ToolResult:
        """WARN and ERROR lines across every service, counted before and after `pivot`, largest increase first."""
        args = {"start": start, "end": end, "pivot": pivot}

        async def fetch() -> Evidence | None:
            body, _ = await self.get_json("scan_errors", "/loki/api/v1/query_range",
                                          {"query": '{level=~"ERROR|WARN"}', "start": start, "end": end, "limit": 20000})
            p = datetime.fromisoformat(pivot.replace("Z", "+00:00"))
            counts: dict[str, list[int]] = {}
            sample: dict[str, Counter] = {}
            for stream in body.get("data", {}).get("result", []):
                svc = stream["stream"].get("service", "?")
                for ts, msg in stream["values"]:
                    after = datetime.fromtimestamp(int(ts) / 1e9, UTC) >= p
                    counts.setdefault(svc, [0, 0])[after] += 1
                    if after:
                        sample.setdefault(svc, Counter())[template(msg)] += 1
            return self.error_scan_evidence(counts, sample, start=start, end=end, pivot=pivot, limit=limit,
                                            warnings=body.get("warnings") or [])

        return await self.run("scan_errors", args, fetch)

    def error_scan_evidence(self, counts: dict[str, list[int]], sample: dict[str, Counter], *, start: str, end: str,
                            pivot: str, limit: int, warnings: list[str]) -> Evidence | None:
        """Rank services by the increase in WARN/ERROR lines after the pivot; shared by every backend."""
        if not counts:
            return None
        p = datetime.fromisoformat(pivot.replace("Z", "+00:00"))
        ranked = sorted(counts.items(), key=lambda kv: (-(kv[1][1] - kv[1][0]), -kv[1][1], kv[0]))
        lines = [f"WARN/ERROR lines per service, before -> after {hhmm(p)}, largest increase first:"]
        for svc, (b, a) in ranked[:limit]:
            top = sample.get(svc, Counter()).most_common(1)
            lines.append(f"  {svc}: {b} -> {a}" + (f"; most common after: {top[0][0][:140]}" if top else ""))
        partial = bool(warnings)
        if partial:
            lines.append("WARNING: " + "; ".join(warnings))
        return self.evidence(query={"scan": "errors", "start": start, "end": end, "pivot": pivot},
                             summary="\n".join(lines),
                             records=[{"service": s, "before": c[0], "after": c[1]} for s, c in ranked[:limit]],
                             completeness=Completeness.PARTIAL if partial else Completeness.COMPLETE)
