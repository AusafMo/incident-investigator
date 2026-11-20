"""ITBench-Lite sense check: import a few real SRE snapshots into the world format and compare loosely.

Unscored. It answers one question: does the system hold up on telemetry it was never tuned on?

Import (streamed; raw files are never stored):
    alerts           app-namespace alerts become the incident (impact start = start of the densest alert burst)
    k8s events       become logs of service "kubernetes" (scale-ups and restarts stay events, not deploys)
    k8s objects      summarised specs (Deployments, Services, ConfigMaps, Secret keys, NetworkPolicies, quotas)
                     become object versions; a Deployment whose pod template changed becomes a rollout
                     (a deployment record plus a diff readable with compare_versions)
    otel logs        WARN/ERROR kept, INFO sampled 1 in 100, load generator dropped, capped
    otel traces      parent/child spans across services and client spans to known hosts become topology
                     edges; spans in the incident window become trace records (errors kept, OK sampled)
    pod metrics      memory, CPU, restarts and network errors, aggregated per minute per pod
Anything mentioning the chaos-injection tool is dropped, since it would name the fault. ITBench has no
tickets or postmortems, so those tools return no data.
Source: https://huggingface.co/datasets/ibm-research/ITBench-Lite (Apache-2.0).
"""

import ast
import csv
import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

DATASET = "ibm-research/ITBench-Lite"
SNAPSHOT = "snapshots/sre/v0.2-B96DF826-4BB2-4B62-97AB-6D84254C53D7"
RESOLVE = f"https://huggingface.co/datasets/{DATASET}/resolve/main/{SNAPSHOT}"
TREE = f"https://huggingface.co/api/datasets/{DATASET}/tree/main/{SNAPSHOT}"
NAMESPACE = "otel-demo"
OUT = Path("data/itbench")
KEEP_METRICS = {
    "container_memory_working_set_bytes": ("memory_working_set_mib", 1 / 2**20, False),
    "container_cpu_usage_seconds_total": ("cpu_cores", 1.0, True),
    "kube_pod_container_status_restarts_total": ("container_restarts", 1.0, False),
    "container_network_receive_errors_total": ("network_receive_errors_per_min", 60.0, True),
    "container_network_transmit_errors_total": ("network_transmit_errors_per_min", 60.0, True),
}
HOUSEKEEPING_ALERTS = {"InfoInhibitor", "Watchdog"}
OBJECT_KINDS = {"Deployment", "StatefulSet", "DaemonSet", "Service", "ConfigMap", "Secret", "NetworkPolicy",
                "ResourceQuota", "LimitRange", "HorizontalPodAutoscaler", "PodDisruptionBudget"}
SPAN_ATTRIBUTES = ("rpc.service", "rpc.method", "rpc.grpc.status_code", "http.request.method", "http.route",
                   "http.response.status_code", "server.address", "server.port", "peer.service", "db.system",
                   "messaging.system", "messaging.destination.name", "app.product.id", "exception.type")
MAX_SPANS = 15000
_LEVELS = {"INFORMATION": "INFO", "INFORMATIONAL": "INFO", "WARNING": "WARN", "CRITICAL": "ERROR", "FATAL": "ERROR"}
# Kubernetes hash suffixes contain a digit; plain words such as "collector" or "generator" must survive.
_POD_SUFFIX = re.compile(r"-(?=[a-z0-9]*\d)[a-z0-9]{8,10}-[a-z0-9]{5}$|-(?=[a-z0-9]*\d)[a-z0-9]{5}$")
_RS_SUFFIX = re.compile(r"-(?=[a-z0-9]*\d)[a-z0-9]{8,10}$")
csv.field_size_limit(sys.maxsize)


def service_of(name: str) -> str:
    return _RS_SUFFIX.sub("", _POD_SUFFIX.sub("", name or ""))


def _ts(value: str) -> datetime:
    value = value.strip().replace("Z", "+00:00")
    if "+" not in value[10:]:
        value = value[:26] + "+00:00" if "." in value else value + "+00:00"
    return datetime.fromisoformat(value.replace(" ", "T")).astimezone(UTC)


def _iso(ts: datetime) -> str:
    return ts.isoformat().replace("+00:00", "Z")


def _lines(client: httpx.Client, path: str):
    with client.stream("GET", f"{RESOLVE}/{path}", follow_redirects=True) as r:
        r.raise_for_status()
        yield from r.iter_lines()


def _rows(client: httpx.Client, path: str):
    lines = _lines(client, path)
    header = next(lines).split("\t")
    for row in csv.reader(lines, delimiter="\t"):
        if len(row) == len(header):
            yield dict(zip(header, row))


def _parsed(value: str):
    """A JSON value stays structured, so a diff shows the one key that changed; other text is truncated."""
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return str(value)[:300]
    if isinstance(parsed, dict):
        parsed.pop("$schema", None)
    return parsed


def flag_target(flag: str, services: list[str]) -> str | None:
    """The service a flag acts on, from its name: the longest leading run of camelCase words that names a service
    (adFailure -> ad, productCatalogFailure -> product-catalog, loadgeneratorFloodHomepage -> load-generator)."""
    words = re.findall(r"[a-z]+|[A-Z][a-z]*", flag)
    plain = {s.replace("-", ""): s for s in services}
    for k in range(len(words), 0, -1):
        key = "".join(words[:k]).lower()
        if key in plain:
            return plain[key]
    return None


def _flag_changes(versions: list[dict], services: list[str]) -> list[dict]:
    """Flag-history records from flag-definition ConfigMaps: a change of a flag's default variant is a flag change,
    as a flag system's audit log would record it."""
    out, last = [], {}
    for v in versions:
        if v["kind"] != "ConfigMap":
            continue
        for key, value in v["spec"].get("data", {}).items():
            flags = value.get("flags") if isinstance(value, dict) else None
            if not isinstance(flags, dict):
                continue
            for name, spec in flags.items():
                variant = spec.get("defaultVariant") if isinstance(spec, dict) else None
                prev = last.get((v["name"], key, name))
                last[(v["name"], key, name)] = variant
                if prev is None or prev == variant:
                    continue
                on = str(variant).lower() not in ("off", "false", "0")
                out.append({"flag": name, "service": flag_target(name, services) or v["name"], "at": v["at"],
                            "action": "enabled" if on else "disabled", "rollout_percent": 100 if on else 0,
                            "actor": "flag-config", "note": f"defaultVariant {prev} -> {variant} in ConfigMap {v['name']}"})
    return out


def _summarise(obj: dict) -> dict | None:
    """The parts of an object that can explain a fault, without status, managed fields or other churn."""
    kind, spec = obj.get("kind"), obj.get("spec") or {}
    if kind in ("Deployment", "StatefulSet", "DaemonSet"):
        pod = (spec.get("template") or {}).get("spec") or {}
        containers = {}
        for c in pod.get("containers", []):
            env = {}
            for e in c.get("env", []):
                ref = e.get("valueFrom") or {}
                src = ref.get("secretKeyRef") or ref.get("configMapKeyRef") or ref.get("fieldRef") or {}
                env[e["name"]] = str(e.get("value", "")) if "value" in e else f"<from {src.get('name') or src.get('fieldPath', 'ref')}>"
            containers[c["name"]] = {"image": c.get("image"), "env": env, "resources": c.get("resources", {}),
                                     "ports": [p.get("containerPort") for p in c.get("ports", [])],
                                     "args": c.get("args", []), "command": c.get("command", [])}
        return {"replicas": spec.get("replicas"), "containers": containers,
                "node_selector": pod.get("nodeSelector", {}), "service_account": pod.get("serviceAccountName")}
    if kind == "Service":
        return {"type": spec.get("type"), "selector": spec.get("selector", {}),
                "ports": [{"port": p.get("port"), "target": p.get("targetPort"), "name": p.get("name")}
                          for p in spec.get("ports", [])]}
    if kind == "ConfigMap":
        return {"data": {k: _parsed(v) for k, v in (obj.get("data") or {}).items()}}
    if kind == "Secret":
        return {"keys": sorted((obj.get("data") or {}).keys())}
    return spec or None


def _objects(client: httpx.Client, base: str, until: datetime) -> list[dict]:
    """Distinct versions of each object in the app namespace, oldest first."""
    last: dict[tuple[str, str], dict] = {}
    versions = []
    for row in _rows(client, f"{base}/k8s_objects_raw.tsv"):
        try:
            body = json.loads(row["Body"])
        except (json.JSONDecodeError, KeyError):
            continue
        obj = body.get("object", body) if isinstance(body, dict) else {}
        meta = obj.get("metadata") or {}
        if (obj.get("kind") not in OBJECT_KINDS or meta.get("namespace") != NAMESPACE
                or "chaos" in json.dumps(obj).lower()):
            continue
        at = _ts(row["Timestamp"])
        if at > until:
            continue
        # Snapshots are periodic; the last managed-field write is when the spec actually changed.
        writes = [_ts(m["time"]) for m in meta.get("managedFields", []) if m.get("time")]
        changed_at = max(writes, default=at)
        spec = _summarise(obj)
        if spec is None:
            continue
        key = (obj["kind"], meta["name"])
        if last.get(key) == spec:
            continue
        first_seen = key not in last
        last[key] = spec
        versions.append({"kind": key[0], "name": key[1], "at": _iso(at if first_seen else min(changed_at, at)),
                         "spec": spec})
    return sorted(versions, key=lambda v: v["at"])


def _rollouts(versions: list[dict]) -> tuple[list[dict], list[dict]]:
    """Deployments whose pod template changed (a real rollout, not a scale), as deploy records and diffs."""
    from incident_investigator.infrastructure.connectors.infrastructure.kubernetes import (
        diff_lines,
    )

    deployments, comparisons, seen = [], [], {}
    for v in versions:
        if v["kind"] not in ("Deployment", "StatefulSet", "DaemonSet"):
            continue
        prev = seen.get(v["name"])
        seen[v["name"]] = v
        if prev is None or prev["spec"]["containers"] == v["spec"]["containers"]:
            continue
        n = sum(1 for d in deployments if d["service"] == v["name"])
        base_ref = f"{v['name']}-r{n}" if n else f"{v['name']}-observed"
        head_ref = f"{v['name']}-r{n + 1}"
        at = _ts(v["at"])
        lines = diff_lines(prev["spec"]["containers"], v["spec"]["containers"])
        deployments.append({"id": len(deployments) + 1, "service": v["name"], "ref": head_ref,
                            "sha": hashlib.sha1(head_ref.encode()).hexdigest()[:10], "created_at": _iso(at), "creator": "kubernetes",
                            "description": f"pod template changed ({len(lines)} lines); previous {base_ref}",
                            "statuses": [{"state": "in_progress", "at": _iso(at)},
                                         {"state": "success", "at": _iso(at + timedelta(minutes=1))}]})
        comparisons.append({"service": v["name"], "base": base_ref, "head": head_ref,
                            "files": [{"filename": f"k8s/{v['kind'].lower()}/{v['name']}.yaml",
                                       "patch": "\n".join(lines)}],
                            "commits": [{"sha": deployments[-1]["sha"], "message": "pod template update"}]})
    return deployments, comparisons


def _traces(client: httpx.Client, base: str, t0: datetime, t1: datetime,
            hosts: set[str]) -> tuple[dict[str, set[str]], list[dict]]:
    """Caller -> callee edges from the whole file, and the window's spans (errors kept, OK sampled 1 in 20)."""
    service_of_span: dict[str, str] = {}
    child_of: list[tuple[str, str]] = []
    edges: dict[str, set[str]] = defaultdict(set)
    spans, ok_seen = [], 0
    for row in _rows(client, f"{base}/otel_traces_raw.tsv"):
        svc = row.get("ServiceName", "")
        if not svc or svc == "load-generator" or "chaos" in row.get("SpanName", "").lower():
            continue
        service_of_span[row["SpanId"]] = svc
        if row.get("ParentSpanId"):
            child_of.append((row["ParentSpanId"], svc))
        kind = row.get("SpanKind", "")
        attrs_raw = row.get("SpanAttributes", "")
        if kind in ("Client", "Producer") and attrs_raw:
            for key in ("server.address", "peer.service", "net.peer.name", "messaging.system", "db.system"):
                m = re.search(rf"'{re.escape(key)}': '([^']+)'", attrs_raw)
                host = m.group(1).split(":")[0].split(".")[0] if m else ""
                if host in hosts and host != svc:
                    edges[svc].add(host)
        at = _ts(row["Timestamp"])
        if not t0 <= at <= t1 or len(spans) >= MAX_SPANS:
            continue
        error = row.get("StatusCode") == "Error"
        if not error:
            ok_seen += 1
            if ok_seen % 20:
                continue
        try:
            attrs = ast.literal_eval(attrs_raw) if attrs_raw else {}
        except (ValueError, SyntaxError):
            attrs = {}
        keep = {k: str(attrs[k])[:120] for k in SPAN_ATTRIBUTES if k in attrs}
        if error and row.get("StatusMessage"):
            keep["status.message"] = row["StatusMessage"][:300]
        spans.append({"trace_id": row["TraceId"], "span_id": row["SpanId"], "ts": _iso(at), "service": svc,
                      "operation": row.get("SpanName", "")[:120],
                      "duration_ms": round(int(row.get("Duration") or 0) / 1e6, 3),
                      "status": "error" if error else "ok", "attributes": keep})
    for parent, child in child_of:
        caller = service_of_span.get(parent)
        if caller and caller != child:
            edges[caller].add(child)
    return edges, spans


def import_scenario(n: int, client: httpx.Client | None = None) -> Path:
    client = client or httpx.Client(timeout=120)
    base = f"Scenario-{n}"
    files = {x["path"].split("/")[-1]: x for x in client.get(f"{TREE}/{base}").json()}
    if "alerts" not in files:
        raise SystemExit(f"Scenario {n} not found")

    # Alerts -> incident
    alert_files = sorted(x["path"].split("/")[-1] for x in client.get(f"{TREE}/{base}/alerts").json())
    first: dict[tuple[str, str], dict] = {}
    # Alerts already active before the first snapshot are background noise, not this incident.
    snapshot_start = datetime.strptime(alert_files[0][len("alerts_at_"):-len(".json")], "%Y-%m-%dT%H-%M-%S.%f").replace(tzinfo=UTC)
    for name in alert_files:
        body = client.get(f"{RESOLVE}/{base}/alerts/{name}", follow_redirects=True).json()
        if isinstance(body, dict):  # some snapshots wrap the list: {"data": {"alerts": [...]}} or {"alerts": [...]}
            body = body.get("alerts") or (body.get("data") or {}).get("alerts") or []
        for a in body:
            if not isinstance(a, dict):
                continue
            labels = a.get("labels", {})
            if (labels.get("namespace") != NAMESPACE or a.get("state") != "firing" or "chaos" in json.dumps(a).lower()
                    or labels.get("alertname") in HOUSEKEEPING_ALERTS
                    or _ts(a["activeAt"]) < snapshot_start - timedelta(minutes=1)):
                continue
            svc = (labels.get("service_name") or labels.get("service") or service_of(labels.get("pod", ""))
                   or service_of(labels.get("deployment", "")) or "cluster")
            key = (labels.get("alertname", "alert"), svc)
            at = _ts(a["activeAt"])
            if key not in first or at < first[key]["at"]:
                desc = a.get("annotations", {}).get("description") or a.get("annotations", {}).get("summary", "")
                first[key] = {"name": key[0], "service": svc, "at": at, "summary": desc}
    if not first:
        raise SystemExit(f"Scenario {n}: no firing alerts in {NAMESPACE}")
    alerts = sorted(first.values(), key=lambda a: a["at"])
    impact = burst_start(alerts)
    t0, t1 = impact - timedelta(minutes=30), impact + timedelta(minutes=30)

    # Kubernetes events -> logs
    logs = []
    for row in _rows(client, f"{base}/k8s_events_raw.tsv"):
        try:
            obj = json.loads(row["Body"]).get("object", {})
        except (json.JSONDecodeError, AttributeError):
            continue
        inv = obj.get("involvedObject", {})
        if inv.get("namespace") != NAMESPACE or "chaos" in json.dumps(obj).lower():
            continue
        at = _ts(obj.get("lastTimestamp") or obj.get("eventTime") or row["TimestampTime"])
        if not t0 - timedelta(hours=6) <= at <= t1:
            continue
        msg = f"k8s {obj.get('reason')}: {obj.get('message', '')} ({inv.get('kind')}/{inv.get('name')})"
        logs.append({"ts": _iso(at), "service": "kubernetes", "level": "WARN" if obj.get("type") == "Warning" else "INFO",
                     "message": msg[:500], "labels": {"object": service_of(inv.get("name", ""))}})

    # OTel logs
    kept, info_seen = 0, 0
    for row in _rows(client, f"{base}/otel_logs_raw.tsv"):
        svc = row.get("ServiceName", "")
        if not svc or svc == "load-generator" or f"'k8s.namespace.name': '{NAMESPACE}'" not in row.get("ResourceAttributes", ""):
            continue
        at = _ts(row["TimestampTime"])
        if not t0 <= at <= t1 or "chaos" in row["Body"].lower():
            continue
        level = (row.get("SeverityText") or "INFO").upper()
        level = _LEVELS.get(level, level)
        if level in ("DEBUG", "TRACE"):
            continue
        if level == "INFO":
            info_seen += 1
            if info_seen % 100:
                continue
        logs.append({"ts": _iso(at), "service": svc, "level": level, "message": row["Body"][:500], "labels": {}})
        kept += 1
        if kept >= 6000:
            break

    # Pod metrics, aggregated per minute
    pods = [x["path"].split("/")[-1] for x in client.get(f"{TREE}/{base}/metrics").json()]
    series: dict[tuple[str, str, str], dict[datetime, list[float]]] = defaultdict(lambda: defaultdict(list))
    for name in pods:
        for line in _lines(client, f"{base}/metrics/{name}"):
            metric = line.split("\t", 1)[0]
            if metric not in KEEP_METRICS:
                continue
            parts = line.split("\t")
            if len(parts) < 6 or parts[4] != NAMESPACE:
                continue
            try:
                tags = ast.literal_eval(parts[5])
            except (ValueError, SyntaxError):
                tags = {}
            if tags.get("container") in (None, "", "POD"):
                continue
            try:
                value = float(parts[2])
                at = _ts(parts[1]).replace(second=0, microsecond=0)
            except ValueError:
                continue
            series[(metric, service_of(parts[3]), parts[3])][at].append(value)
    metrics = []
    for (metric, svc, pod), points in series.items():
        out_name, scale, counter = KEEP_METRICS[metric]
        ordered = sorted((t, max(v)) for t, v in points.items() if t0 <= t <= t1)
        if counter:
            ordered = [(t, max(0.0, (v - pv) / max((t - pt).total_seconds(), 1))) for (pt, pv), (t, v) in zip(ordered, ordered[1:])]
        if len(ordered) >= 3:
            metrics.append({"metric": out_name, "labels": {"service": svc, "pod": pod},
                            "points": [[_iso(t), round(v * scale, 4)] for t, v in ordered]})

    objects = _objects(client, base, t1)
    deployments, comparisons = _rollouts(objects)
    workloads = {o["name"] for o in objects if o["kind"] in ("Deployment", "StatefulSet", "DaemonSet", "Service")}
    services = sorted({m["labels"]["service"] for m in metrics} | {l["service"] for l in logs if l["service"] != "kubernetes"}
                      | workloads)
    edges, spans = _traces(client, base, t0, t1, set(services))
    services = sorted(set(services) | {sp["service"] for sp in spans} | set(edges))
    baselines = defaultdict(dict)
    for m in metrics:
        early = [v for t, v in m["points"] if _ts(t) < impact - timedelta(minutes=5)]
        if early:
            baselines[m["labels"]["service"]][m["metric"]] = round(sum(early) / len(early), 3)

    out = OUT / f"itb-{n:03d}"
    world = out / "world"
    world.mkdir(parents=True, exist_ok=True)
    top = next(a for a in alerts if a["at"] >= impact)
    (out / "incident.json").write_text(json.dumps({
        "id": f"ITB-{n}", "title": f"{top['name']} on {top['service']}", "severity": "SEV2",
        "description": "Alerts firing in the application namespace: " + "; ".join(
            f"{a['name']} on {a['service']}: {a['summary']}" for a in alerts[:6]),
        "impact_started_at": _iso(impact), "declared_at": _iso(impact + timedelta(minutes=5)),
        "affected_services": affected(alerts),
        "alerts": [{"name": a["name"], "service": a["service"], "fired_at": _iso(a["at"]), "summary": a["summary"][:300]}
                   for a in alerts[:10]], "reports": [], "error_signature": None}, indent=2))
    (world / "context.json").write_text(json.dumps({
        "services": [{"name": s, "owner": "otel-demo", "tier": 2, "repo": f"otel-demo/{s}",
                      "depends_on": sorted(edges.get(s, set()))} for s in services],
        "slos": {}, "baselines": baselines, "runbooks": {}}, indent=2))
    for name, rows in (("logs.jsonl", logs), ("metrics.jsonl", metrics), ("deployments.jsonl", deployments),
                       ("comparisons.jsonl", comparisons), ("objects.jsonl", objects), ("spans.jsonl", spans)):
        (world / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    flags = _flag_changes(objects, services)
    (world / "flags.jsonl").write_text("".join(json.dumps(r) + "\n" for r in flags))
    for name in ("tickets.jsonl", "incidents.jsonl"):
        (world / name).write_text("")
    (world / "faults.json").write_text("[]")
    answers = OUT / "answers"
    answers.mkdir(parents=True, exist_ok=True)
    answer = client.get(f"{RESOLVE}/{base}/ground_truth.yaml", follow_redirects=True).text
    (answers / f"itb-{n:03d}.yaml").write_text(answer)
    # The fault entity set, resolved against this import's catalogue (written at import time, before any run).
    (answers / f"itb-{n:03d}.entities.json").write_text(json.dumps(entities(answer, services)))
    return out


def burst_start(alerts: list[dict], window: timedelta = timedelta(minutes=10)) -> datetime:
    """Impact start: the first alert of the densest burst of service alerts, not the first alert overall.

    A lone alert well before the burst is usually background noise (the demo's load generator keeps a low error
    rate on the proxy). It stays in the incident's alert list, so the agents can still weigh it.
    """
    services = [a for a in alerts if a["service"] != "cluster" and not a["service"].startswith("prometheus")] or alerts
    return max(services, key=lambda a: (sum(a["at"] <= b["at"] < a["at"] + window for b in services),
                                        -a["at"].timestamp()))["at"]


def affected(alerts: list[dict]) -> list[str]:
    """Services in the order they started alerting, without cluster-level and monitoring components."""
    out: list[str] = []
    for a in alerts:
        svc = a["service"]
        if svc != "cluster" and not svc.startswith("prometheus") and svc not in out:
            out.append(svc)
    return out[:8]


# ITBench fault category -> the taxonomy categories that describe it (docs/EVAL_PROTOCOL.md §2.6).
CATEGORY_MAP = {"Change": {"bad_deploy", "config_change", "feature_flag", "schema_change"},
                "Configuration": {"config_change"}, "Configuration Setting": {"config_change", "feature_flag"},
                "Resource": {"resource_exhaustion", "noisy_neighbour"},
                "Network": {"dependency_outage", "dns_failure"}}
CONTAMINATED = (16, 21, 34, 80)  # used while building the importer; never part of the quotable set


def entities(answer_yaml: str, services: list[str]) -> list[str]:
    """The fault entity set E: catalogue services matched by the root-cause group's filters; for a chaos-injected
    fault, also the workloads it acts on (its first propagation targets and the services its condition names)."""
    import yaml

    doc = yaml.safe_load(answer_yaml) or {}
    groups = {g["id"]: g for g in doc.get("groups") or []}
    roots = [g for g in groups.values() if g.get("root_cause")]
    found: set[str] = set()
    if any(g.get("kind") in ("ConfigMap", "Secret") for g in roots):
        # A configuration object: its owning service, plus the services the flags named in the fault act on.
        root = _root_fault(doc)
        owner = re.sub(r"-(config|cm|secret)(-\d+)?$", "", root["entity"]["name"]) if root else ""
        found |= {owner} & set(services)
        for word in re.findall(r"[a-z]+(?:[A-Z][a-z]*)+", (root or {}).get("condition", "")):
            if target := flag_target(word, services):
                found.add(target)
    root_ids = {g["id"] for g in roots}
    chaos = any(g.get("kind", "").endswith("Chaos") for g in roots)
    # A chaos object is not a workload: the workloads it acts on are its first propagation targets. For any other
    # root cause the first targets are already symptoms (itb-034: the misconfigured cache's first target is cart).
    targets = [groups[p["target"]] for p in doc.get("propagations") or []
               if chaos and p.get("source") in root_ids and p.get("target") in groups]
    for g in roots + targets:
        for pattern in g.get("filter") or []:
            found |= {s for s in services if re.fullmatch(pattern, s) or re.fullmatch(pattern, f"{s}-x")}
    if chaos:  # the workloads a chaos object targets are also named in the fault condition
        condition = " ".join(f.get("condition", "") for f in doc.get("fault") or []).lower()
        found |= {s for s in services if re.search(rf"(?<![\w-]){re.escape(s)}(?![\w-])", condition)}
    return sorted(found)


def has_root_cause(answer_yaml: str) -> bool:
    import yaml

    return any(g.get("root_cause") for g in (yaml.safe_load(answer_yaml) or {}).get("groups") or [])


def _root_fault(doc: dict) -> dict | None:
    """The fault entry for the root cause. Older answer files also list symptom services as faults."""
    faults = doc.get("fault") or []
    roots = [g for g in doc.get("groups") or [] if g.get("root_cause")]
    for f in faults:
        name = f.get("entity", {}).get("name", "")
        if any(name == g["id"] or g["id"].startswith(name) or any(re.fullmatch(p, name) for p in g.get("filter") or [])
               for g in roots):
            return f
    return faults[0] if faults else None


def fault_category(answer_yaml: str) -> tuple[str, str]:
    import yaml

    fault = _root_fault(yaml.safe_load(answer_yaml) or {}) or {}
    return fault.get("category", ""), fault.get("condition", "")


def compare(run_dir: Path, n: int) -> dict:
    """Strict ITBench scoring: the named service must be in the fault entity set and its category must describe the
    fault class; strict credit also needs a conclusive verdict. The alert-service floor shows what naming the first
    alerting service would have scored, so trivial credit is visible."""
    report = json.loads((run_dir / "report.json").read_text())
    answers = OUT / "answers"
    from incident_investigator.evaluation.grader import check_frozen

    for name in (f"itb-{n:03d}.entities.json", f"itb-{n:03d}.yaml"):
        check_frozen(answers / name)
    entity_set = json.loads((answers / f"itb-{n:03d}.entities.json").read_text())
    category, condition = fault_category((answers / f"itb-{n:03d}.yaml").read_text())
    incident = json.loads((OUT / f"itb-{n:03d}" / "incident.json").read_text())
    top = (report.get("hypotheses") or [{}])[0]
    rc = report.get("root_cause") or {}
    named, named_cat = rc.get("service") or top.get("service") or "", rc.get("category") or top.get("category") or ""
    service_hit = named in entity_set
    category_hit = named_cat in CATEGORY_MAP.get(category, set())
    first_alerting = (incident.get("affected_services") or [""])[0]
    return {"scenario": f"itb-{n:03d}", "fault": f"{category}: {condition}", "entities": entity_set,
            "verdict": report["verdict"], "named_service": named, "category": named_cat,
            "service_hit": service_hit, "category_hit": category_hit,
            "strict": report["verdict"] == "conclusive" and service_hit and category_hit,
            "alert_service_floor": first_alerting in entity_set,
            "leading_hypothesis": top.get("statement", "")[:200]}


def select(wanted: int = 12, client: httpx.Client | None = None) -> tuple[list[int], list[tuple[int, str]]]:
    """The pre-registered selection rule: scenario numbers in ascending order, skipping the contaminated ones; keep
    the first `wanted` that import with a firing app-namespace alert and a root-cause group. Every skip is recorded."""
    client = client or httpx.Client(timeout=120)
    listing = client.get(TREE).json()
    numbers = sorted(int(x["path"].rsplit("-", 1)[1]) for x in listing if "/Scenario-" in x["path"])
    kept, skipped = [], []
    for n in numbers:
        if len(kept) >= wanted:
            break
        if n in CONTAMINATED:
            skipped.append((n, "contaminated (used while building the importer)"))
            continue
        answer = client.get(f"{RESOLVE}/Scenario-{n}/ground_truth.yaml", follow_redirects=True)
        if answer.status_code != 200 or not has_root_cause(answer.text):
            skipped.append((n, "no ground truth with a root-cause group"))
            continue
        try:
            import_scenario(n, client)
        except SystemExit as exc:
            skipped.append((n, str(exc)))
            continue
        kept.append(n)
    return kept, skipped
