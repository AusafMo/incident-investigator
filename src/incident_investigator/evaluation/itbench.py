"""ITBench-Lite sense check: import a few real SRE snapshots into the world format and compare loosely.

Unscored. It answers one question: does the system hold up on telemetry it was never tuned on?

Import (streamed; raw files are never stored):
    alerts           app-namespace alerts become the incident (earliest firing time = impact start)
    k8s events       become logs of service "kubernetes"; ScalingReplicaSet events become deployment records
    otel logs        WARN/ERROR kept, INFO sampled 1 in 100, load generator dropped, capped
    pod metrics      memory, CPU, restarts and network errors, aggregated per minute per pod
Not imported: traces (460 MB each), Kubernetes object specs. Anything mentioning the chaos-injection tool is
dropped, since it would name the fault. ITBench has no deploy diffs, tickets or postmortems, so those tools
return no data. Source: https://huggingface.co/datasets/ibm-research/ITBench-Lite (Apache-2.0).
"""

import ast
import csv
import io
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
    impact = alerts[0]["at"]
    t0, t1 = impact - timedelta(minutes=30), impact + timedelta(minutes=30)

    # Kubernetes events -> logs + deployments
    logs, deployments = [], []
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
        if obj.get("reason") == "ScalingReplicaSet" and inv.get("kind") == "Deployment" and "Scaled up" in obj.get("message", ""):
            rs = re.search(r"replica set (\S+)", obj["message"])
            deployments.append({"id": len(deployments) + 1, "service": inv["name"], "ref": rs.group(1) if rs else "unknown",
                                "sha": (rs.group(1)[-10:] if rs else "0" * 10), "created_at": _iso(at),
                                "creator": "kubernetes", "description": obj["message"][:200],
                                "statuses": [{"state": "in_progress", "at": _iso(at)},
                                             {"state": "success", "at": _iso(at + timedelta(minutes=1))}]})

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

    services = sorted({m["labels"]["service"] for m in metrics} | {l["service"] for l in logs if l["service"] != "kubernetes"})
    baselines = defaultdict(dict)
    for m in metrics:
        early = [v for t, v in m["points"] if _ts(t) < impact - timedelta(minutes=5)]
        if early:
            baselines[m["labels"]["service"]][m["metric"]] = round(sum(early) / len(early), 3)

    out = OUT / f"itb-{n:03d}"
    world = out / "world"
    world.mkdir(parents=True, exist_ok=True)
    top = alerts[0]
    (out / "incident.json").write_text(json.dumps({
        "id": f"ITB-{n}", "title": f"{top['name']} on {top['service']}", "severity": "SEV2",
        "description": "Alerts firing in the application namespace: " + "; ".join(
            f"{a['name']} on {a['service']}: {a['summary']}" for a in alerts[:6]),
        "impact_started_at": _iso(impact), "declared_at": _iso(impact + timedelta(minutes=5)),
        "affected_services": affected(alerts),
        "alerts": [{"name": a["name"], "service": a["service"], "fired_at": _iso(a["at"]), "summary": a["summary"][:300]}
                   for a in alerts[:10]], "reports": [], "error_signature": None}, indent=2))
    (world / "context.json").write_text(json.dumps({
        "services": [{"name": s, "owner": "otel-demo", "tier": 2, "repo": f"otel-demo/{s}", "depends_on": []} for s in services],
        "slos": {}, "baselines": baselines, "runbooks": {}}, indent=2))
    for name, rows in (("logs.jsonl", logs), ("metrics.jsonl", metrics), ("deployments.jsonl", deployments)):
        (world / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    for name in ("spans.jsonl", "comparisons.jsonl", "flags.jsonl", "tickets.jsonl", "incidents.jsonl"):
        (world / name).write_text("")
    (world / "faults.json").write_text("[]")
    answers = OUT / "answers"
    answers.mkdir(parents=True, exist_ok=True)
    (answers / f"itb-{n:03d}.yaml").write_text(client.get(f"{RESOLVE}/{base}/ground_truth.yaml", follow_redirects=True).text)
    return out


def affected(alerts: list[dict]) -> list[str]:
    """Services in the order they started alerting, without cluster-level and monitoring components."""
    out: list[str] = []
    for a in alerts:
        svc = a["service"]
        if svc != "cluster" and not svc.startswith("prometheus") and svc not in out:
            out.append(svc)
    return out[:8]


def fault_service(answer_yaml: str) -> tuple[str, str, str]:
    """(service token, category, condition) of the root-cause entity, from ITBench's ground truth."""
    name = re.search(r"name:\s*(\S+)", answer_yaml)
    cat = re.search(r"category:\s*(\S+)", answer_yaml)
    cond = re.search(r"condition:\s*(.+)", answer_yaml)
    token = (name.group(1) if name else "").removeprefix("otel-demo-")
    token = re.sub(r"-(deployment|service|pod)(-\d+)?$|-(memory-stress|jvm-chaos|network-partition|namespace-\d+)$", "", token)
    return token, cat.group(1) if cat else "", cond.group(1).strip() if cond else ""


def compare(run_dir: Path, n: int) -> dict:
    report = json.loads((run_dir / "report.json").read_text())
    token, category, condition = fault_service((OUT / "answers" / f"itb-{n:03d}.yaml").read_text())
    top = (report.get("hypotheses") or [{}])[0]
    named = (report.get("root_cause") or {}).get("service") or top.get("service") or ""
    return {"scenario": f"itb-{n:03d}", "fault": f"{category}: {condition}", "fault_service": token,
            "verdict": report["verdict"], "named_service": named,
            "service_match": bool(token) and (token in named or named in token),
            "category": (report.get("root_cause") or {}).get("category") or top.get("category"),
            "leading_hypothesis": top.get("statement", "")[:200]}
