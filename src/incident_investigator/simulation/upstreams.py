"""Synthetic upstreams that speak each vendor's real HTTP API and serve a scenario world.

Wire-faithful subsets:
    Prometheus  GET /api/v1/query_range         selector + label matchers only (no functions)
    Loki        GET /loki/api/v1/query_range    stream selector + line filters (|= != |~ !~)
    GitHub      GET /repos/{o}/{r}/deployments, /deployments/{id}/statuses, /compare/{base}...{head}
    Slack       POST /api/chat.postMessage, /api/chat.update
Fixture-backed (same connector interface, simple JSON): traces, flags, tickets, past incidents, context.
Unsupported query syntax is answered the way the real API would: 400 with an error body.
"""

import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from incident_investigator.simulation.faults import FaultInjector, FaultMiddleware, apply_fault
from incident_investigator.simulation.world import World

BASE_URLS = {
    "prometheus": "http://prometheus.sim",
    "loki": "http://loki.sim",
    "github": "http://github.sim",
    "slack": "http://slack.sim/api/",
    "fixtures": "http://fixtures.sim",
}

_SELECTOR = re.compile(r'^\s*([a-zA-Z_:][a-zA-Z0-9_:]*)?\s*(?:\{(.*)\})?\s*$')
_MATCHER = re.compile(r'\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(=~|!~|!=|=)\s*"([^"]*)"\s*')
_LOG_FILTER = re.compile(r'\s*(\|=|!=|\|~|!~)\s*"((?:[^"\\]|\\.)*)"')


def parse_time(value: str) -> datetime:
    try:
        number = float(value)
    except ValueError:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    if number > 1e14:  # nanoseconds (Loki)
        number /= 1e9
    return datetime.fromtimestamp(number, UTC)


class Matchers:
    """PromQL/LogQL label matchers: =, !=, =~ and !~ (regexes fully anchored, as in Prometheus)."""

    def __init__(self, items: list[tuple[str, str, str]]) -> None:
        self.items = items

    def __call__(self, labels: dict[str, str]) -> bool:
        for key, op, value in self.items:
            actual = labels.get(key, "")
            ok = {"=": actual == value, "!=": actual != value,
                  "=~": re.fullmatch(value, actual) is not None, "!~": re.fullmatch(value, actual) is None}[op]
            if not ok:
                return False
        return True


def _matchers(body: str | None) -> Matchers:
    if not body or not body.strip():
        return Matchers([])
    out = []
    for part in body.split(","):
        m = _MATCHER.fullmatch(part)
        if not m:
            raise ValueError(f"unsupported matcher: {part.strip()!r}")
        out.append((m.group(1), m.group(2), m.group(3)))
    return Matchers(out)


def _bad(error: str) -> JSONResponse:
    return JSONResponse({"status": "error", "errorType": "bad_data", "error": error}, status_code=400)


def _in(ts: datetime, start: datetime, end: datetime) -> bool:
    return start <= ts <= end


def prometheus_app(world: World) -> FastAPI:
    app = FastAPI()

    @app.get("/api/v1/query_range")
    async def query_range(request: Request, query: str, start: str, end: str, step: str = "60s"):
        m = _SELECTOR.fullmatch(query)
        if not m or not (m.group(1) or (m.group(2) or "").strip()):
            return _bad(f"unsupported query (selectors only): {query}")
        try:
            labels = _matchers(m.group(2))
        except ValueError as exc:
            return _bad(str(exc))
        t0, t1 = parse_time(start), parse_time(end)
        result, warnings = [], []
        for s in world.series:
            if (m.group(1) and s.metric != m.group(1)) or not labels({"__name__": s.metric, **s.labels}):
                continue
            points = [(ts, v) for ts, v in s.points if _in(ts, t0, t1)]
            points, coverage = apply_fault(request.state, points)
            if coverage < 1.0:
                warnings.append(f"partial response: {int(coverage * 100)}% of the range returned")
            if points:
                result.append({"metric": {"__name__": s.metric, **s.labels},
                               "values": [[ts.timestamp(), f"{v:g}"] for ts, v in points]})
        body: dict[str, Any] = {"status": "success", "data": {"resultType": "matrix", "result": result}}
        if warnings:
            body["warnings"] = sorted(set(warnings))
        return body

    @app.get("/api/v1/series")
    async def series(request: Request):
        matches = request.query_params.getlist("match[]")
        out = []
        for match in matches:
            m = _SELECTOR.fullmatch(match)
            if not m:
                return _bad(f"unsupported match: {match}")
            try:
                labels = _matchers(m.group(2))
            except ValueError as exc:
                return _bad(str(exc))
            for s in world.series:
                if (m.group(1) in (None, s.metric)) and labels({"__name__": s.metric, **s.labels}):
                    out.append({"__name__": s.metric, **s.labels})
        return {"status": "success", "data": out}

    return app


def loki_app(world: World) -> FastAPI:
    app = FastAPI()

    @app.get("/loki/api/v1/query_range")
    async def query_range(request: Request, query: str, start: str, end: str, limit: int = 100,
                          direction: str = "backward"):
        brace = query.find("}")
        if not query.strip().startswith("{") or brace < 0:
            return _bad(f"unsupported query (stream selector required): {query}")
        try:
            labels = _matchers(query.strip()[1:brace])
        except ValueError as exc:
            return _bad(str(exc))
        rest, filters, pos = query[brace + 1:], [], 0
        while pos < len(rest.rstrip()):
            f = _LOG_FILTER.match(rest, pos)
            if not f:
                return _bad(f"unsupported pipeline stage near: {rest[pos:].strip()!r}")
            filters.append((f.group(1), f.group(2).replace('\\"', '"')))
            pos = f.end()
        t0, t1 = parse_time(start), parse_time(end)

        def keep(line) -> bool:
            stream = {"service": line.service, "level": line.level, **line.labels}
            if not labels(stream) or not _in(line.ts, t0, t1):
                return False
            for op, arg in filters:
                hit = (arg in line.message) if op in ("|=", "!=") else bool(re.search(arg, line.message))
                if hit != (op in ("|=", "|~")):
                    return False
            return True

        lines = sorted((l for l in world.logs if keep(l)), key=lambda l: l.ts, reverse=direction == "backward")
        lines, coverage = apply_fault(request.state, lines)
        lines = lines[:limit]
        streams: dict[tuple, list] = {}
        for l in lines:
            key = tuple(sorted({"service": l.service, "level": l.level, **l.labels}.items()))
            streams.setdefault(key, []).append([str(int(l.ts.timestamp() * 1e9)), l.message])
        body: dict[str, Any] = {"status": "success", "data": {
            "resultType": "streams", "result": [{"stream": dict(k), "values": v} for k, v in streams.items()]}}
        if coverage < 1.0:
            body["warnings"] = [f"partial response: {int(coverage * 100)}% of matching lines returned"]
        return body

    return app


def github_app(world: World) -> FastAPI:
    app = FastAPI()
    repos = {s.repo: s.name for s in world.context.services}

    def service_for(owner: str, repo: str) -> str | None:
        return repos.get(f"{owner}/{repo}")

    def deployment_json(d, owner, repo) -> dict:
        return {"id": d.id, "sha": d.sha, "ref": d.ref, "task": "deploy", "environment": d.environment,
                "description": d.description, "creator": {"login": d.creator},
                "created_at": d.created_at.isoformat().replace("+00:00", "Z"),
                "statuses_url": f"/repos/{owner}/{repo}/deployments/{d.id}/statuses"}

    @app.get("/repos/{owner}/{repo}/deployments")
    async def deployments(request: Request, owner: str, repo: str, environment: str | None = None,
                          per_page: int = 30):
        service = service_for(owner, repo)
        if service is None:
            return JSONResponse({"message": "Not Found"}, status_code=404)
        items = sorted((d for d in world.deployments if d.service == service
                        and (environment is None or d.environment == environment)),
                       key=lambda d: d.created_at, reverse=True)
        items, _ = apply_fault(request.state, items)
        return [deployment_json(d, owner, repo) for d in items[:per_page]]

    @app.get("/repos/{owner}/{repo}/deployments/{deployment_id}/statuses")
    async def statuses(owner: str, repo: str, deployment_id: int):
        d = next((d for d in world.deployments if d.id == deployment_id), None)
        if d is None:
            return JSONResponse({"message": "Not Found"}, status_code=404)
        return [{"id": d.id * 100 + i, "state": s.state, "description": s.description,
                 "environment": d.environment, "created_at": s.at.isoformat().replace("+00:00", "Z")}
                for i, s in sorted(enumerate(d.statuses), key=lambda p: p[1].at, reverse=True)]

    @app.get("/repos/{owner}/{repo}/compare/{basehead}")
    async def compare(request: Request, owner: str, repo: str, basehead: str):
        service = service_for(owner, repo)
        base, _, head = basehead.partition("...")
        c = next((c for c in world.comparisons if c.service == service and c.base == base and c.head == head), None)
        if c is None:
            return JSONResponse({"message": "Not Found"}, status_code=404)
        files, _ = apply_fault(request.state, list(c.files))
        return {"status": "ahead", "ahead_by": len(c.commits), "base_commit": {"sha": base},
                "commits": [{"sha": x.get("sha", ""), "commit": {"message": x.get("message", ""),
                                                                "author": {"name": x.get("author", "")}}}
                            for x in c.commits],
                "files": [{"filename": f.filename, "status": f.status, "patch": f.patch,
                           "additions": f.patch.count("\n+"), "deletions": f.patch.count("\n-")} for f in files]}

    return app


@dataclass
class SlackSink:
    messages: list[dict[str, Any]] = field(default_factory=list)


def slack_app(sink: SlackSink) -> FastAPI:
    app = FastAPI()

    async def body(request: Request) -> dict[str, Any]:
        if request.headers.get("content-type", "").startswith("application/json"):
            return await request.json()
        return dict(await request.form())

    @app.post("/api/chat.postMessage")
    async def post_message(request: Request):
        data = await body(request)
        ts = f"{time.time():.6f}"
        msg = {"ts": ts, "channel": data.get("channel"), "text": data.get("text"), "blocks": data.get("blocks"),
               "thread_ts": data.get("thread_ts")}
        sink.messages.append(msg)
        return {"ok": True, "channel": data.get("channel"), "ts": ts, "message": msg}

    @app.post("/api/chat.update")
    async def update(request: Request):
        data = await body(request)
        for msg in sink.messages:
            if msg["ts"] == data.get("ts"):
                msg.update(text=data.get("text"), blocks=data.get("blocks"))
        return {"ok": True, "channel": data.get("channel"), "ts": data.get("ts")}

    return app


def fixtures_app(world: World) -> FastAPI:
    app = FastAPI()

    def window(start: str | None, end: str | None) -> tuple[datetime, datetime]:
        return (parse_time(start) if start else datetime.min.replace(tzinfo=UTC),
                parse_time(end) if end else datetime.max.replace(tzinfo=UTC))

    def terms(q: str) -> set[str]:
        return {t for t in re.findall(r"[a-z0-9_.-]+", q.lower()) if len(t) > 2}

    @app.get("/traces/search")
    async def traces(request: Request, service: str, start: str | None = None, end: str | None = None,
                     status: str | None = None, operation: str | None = None, limit: int = 50):
        t0, t1 = window(start, end)
        spans = [s for s in world.spans if s.service == service and _in(s.ts, t0, t1)
                 and (status is None or s.status == status) and (operation is None or operation in s.operation)]
        spans, coverage = apply_fault(request.state, sorted(spans, key=lambda s: s.ts))
        return {"spans": [s.model_dump(mode="json") for s in spans[:limit]], "coverage": coverage}

    @app.get("/flags/history")
    async def flags(request: Request, service: str | None = None, flag: str | None = None,
                    start: str | None = None, end: str | None = None):
        t0, t1 = window(start, end)
        items = [f for f in world.flags if (service is None or f.service == service)
                 and (flag is None or f.flag == flag) and _in(f.at, t0, t1)]
        items, coverage = apply_fault(request.state, sorted(items, key=lambda f: f.at))
        return {"changes": [f.model_dump(mode="json") for f in items], "coverage": coverage}

    @app.get("/tickets/search")
    async def tickets(request: Request, q: str = "", start: str | None = None, end: str | None = None):
        t0, t1 = window(start, end)
        want = terms(q)
        items = [t for t in world.tickets if _in(t.created_at, t0, t1)
                 and (not want or want & terms(f"{t.title} {t.body} {' '.join(t.labels)}"))]
        items, coverage = apply_fault(request.state, sorted(items, key=lambda t: t.created_at))
        return {"tickets": [t.model_dump(mode="json") for t in items], "coverage": coverage}

    @app.get("/incidents/similar")
    async def similar(request: Request, q: str = "", service: str | None = None, limit: int = 5):
        want = terms(q)
        scored = []
        for inc in world.incidents:
            overlap = len(want & terms(f"{inc.title} {inc.summary}")) + (3 if service in inc.services else 0)
            if overlap:
                scored.append((overlap, inc))
        items = [inc for _, inc in sorted(scored, key=lambda p: (-p[0], p[1].id))]
        items, coverage = apply_fault(request.state, items)
        return {"incidents": [i.model_dump(mode="json") for i in items[:limit]], "coverage": coverage}

    @app.get("/k8s/objects")
    async def k8s_objects(request: Request, kind: str, name: str):
        versions = sorted((o for o in world.objects if o.kind.lower() == kind.lower() and o.name == name), key=lambda o: o.at)
        if not versions:
            names = sorted({o.name for o in world.objects if o.kind.lower() == kind.lower()})
            return JSONResponse({"message": "Not Found", "known": names[:40]}, status_code=404)
        return {"object": versions[-1].model_dump(mode="json"), "versions": len(versions)}

    @app.get("/k8s/changes")
    async def k8s_changes(request: Request, start: str, end: str, kind: str | None = None):
        t0, t1 = window(start, end)
        by_obj: dict[tuple[str, str], list] = {}
        for o in sorted(world.objects, key=lambda o: o.at):
            if kind is None or o.kind.lower() == kind.lower():
                by_obj.setdefault((o.kind, o.name), []).append(o)
        changes = []
        for (k, n), versions in by_obj.items():
            for prev, cur in zip(versions, versions[1:]):
                if _in(cur.at, t0, t1) and prev.spec != cur.spec:
                    changes.append({"kind": k, "name": n, "at": cur.at.isoformat(), "before": prev.spec, "after": cur.spec})
        changes, coverage = apply_fault(request.state, sorted(changes, key=lambda c: c["at"]))
        return {"changes": changes, "coverage": coverage}

    @app.get("/context/topology")
    async def topology(service: str, depth: int = 1):
        names, frontier = {service}, {service}
        for _ in range(max(1, depth)):
            nxt = set()
            for s in world.context.services:
                if s.name in frontier:
                    nxt |= set(s.depends_on)
                if frontier & set(s.depends_on):
                    nxt.add(s.name)
            frontier = nxt - names
            names |= nxt
        return {"services": [s.model_dump() for s in world.context.services if s.name in names]}

    @app.get("/context/baselines")
    async def baselines(service: str):
        return {"service": service, "baselines": world.context.baselines.get(service, {}),
                "slo": world.context.slos.get(service), "runbook": world.context.runbooks.get(service)}

    return app


def _source_for(name: str):
    def pick(path: str):
        if name == "prometheus":
            return "metrics"
        if name == "loki":
            return "logs"
        if name == "github":
            return "compare" if "/compare/" in path else "deploys" if path.endswith("/deployments") else None
        if name == "fixtures":
            head = path.strip("/").split("/")[0]
            return {"traces": "traces", "flags": "flags", "tickets": "tickets",
                    "incidents": "incidents", "context": "context", "k8s": "kubernetes"}.get(head)
        return None
    return pick


@dataclass
class Upstreams:
    world: World
    injector: FaultInjector
    slack: SlackSink
    apps: dict[str, Any]
    base_urls: dict[str, str]


def build_upstreams(world: World, *, timeout_delay: float) -> Upstreams:
    injector = FaultInjector(world.faults, timeout_delay=timeout_delay)
    slack = SlackSink()
    raw = {"prometheus": prometheus_app(world), "loki": loki_app(world), "github": github_app(world),
           "slack": slack_app(slack), "fixtures": fixtures_app(world)}
    apps = {name: FaultMiddleware(app, injector, _source_for(name)) for name, app in raw.items()}
    return Upstreams(world=world, injector=injector, slack=slack, apps=apps, base_urls=dict(BASE_URLS))


def asgi_transports(upstreams: Upstreams) -> dict[str, Any]:
    """In-process transports for every upstream except Slack, whose SDK needs a real socket."""
    import httpx

    return {name: httpx.ASGITransport(app=app) for name, app in upstreams.apps.items() if name != "slack"}


def repo_map(world: World) -> dict[str, str]:
    return {s.name: s.repo for s in world.context.services}
