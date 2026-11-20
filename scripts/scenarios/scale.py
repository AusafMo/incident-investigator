"""Scaled copies of the scored scenarios: the same fault in a much larger system.

For each data/scenarios/sc-NN this writes data/scenarios/sx-NN (and data/ground_truth/sx-NN.json, a copy of the
answer sheet). The incident, the fault and every original record are unchanged. Added around them:
    - 40 background services in their own dependency graph (with shared infrastructure), owners and baselines
    - steady metrics for each (rate, errors, p99 latency, CPU), some with an hourly batch cycle
    - about 13k log lines: access logs plus routine WARN/ERROR noise at constant rates, so nothing new starts
      at the incident's impact time
    - unrelated changes: deploys over the previous three days (one shortly before impact, a harmless diff) and
      a flag change
The corpus then far exceeds one model context, which is what the original small worlds could not test.
Deterministic: run it again and the files are identical.

    uv run python scripts/scenarios/scale.py            # all sc-* scenarios
"""

import json
import random
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "data"
TEAMS = ["catalog", "growth", "identity", "logistics", "platform", "data", "notifications", "risk"]
DOMAINS = ["catalog-search", "catalog-images", "price-rules", "user-prefs", "user-profile", "session-store", "loyalty",
           "referrals", "wishlist", "reviews-svc", "recommendations-v2", "shipping-rates", "warehouse-sync",
           "returns-svc", "invoice-render", "tax-rates", "fx-rates", "fraud-score", "kyc-check", "consent",
           "push-gateway", "sms-gateway", "newsletter", "ab-assign", "feature-store", "event-collector",
           "clickstream-etl", "report-scheduler", "export-jobs", "audit-log", "search-suggest", "geo-lookup",
           "address-validate", "media-cdn-origin", "thumbnailer", "translation", "support-chat", "status-page"]
INFRA = ["kafka-main", "redis-shared", "postgres-core", "object-store-gw"]
NOISE = [("WARN", "upstream {dep} responded slowly ({ms} ms), within timeout"),
         ("WARN", "cache miss ratio {pct}% above target for key prefix {key}"),
         ("ERROR", "retrying request to {dep} after connection reset (attempt 1/3)"),
         ("WARN", "slow query {ms} ms on table {key}_archive"),
         ("ERROR", "dropped malformed event from client {key}: missing field 'ts'"),
         ("WARN", "GC pause {ms} ms"),
         ("ERROR", "429 from {dep}; backing off 200 ms")]


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def scale(src: Path, rng: random.Random) -> Path:
    sid = "sx-" + src.name.split("-", 1)[1]
    out = src.parent / sid
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(src, out)
    world = out / "world"
    incident = json.loads((out / "incident.json").read_text())
    impact = _ts(incident["impact_started_at"])
    points = [_ts(p[0]) for line in (world / "metrics.jsonl").read_text().splitlines() if line.strip()
              for p in json.loads(line)["points"]]
    start, end = min(points), max(points)
    minutes = int((end - start).total_seconds() // 60)

    context = json.loads((world / "context.json").read_text())
    taken = {s["name"] for s in context["services"]}
    names = [n for n in DOMAINS if n not in taken][:36] + [n for n in INFRA if n not in taken]
    services, metrics, logs = [], [], []
    for i, name in enumerate(names):
        infra = name in INFRA
        deps = [] if infra else sorted(set(rng.sample(INFRA, rng.randint(1, 2)) +
                                           rng.sample([n for n in names if n not in INFRA and n != name], rng.randint(0, 2))))
        services.append({"name": name, "owner": "platform" if infra else rng.choice(TEAMS), "tier": 1 if infra else rng.choice([2, 3]),
                         "repo": f"example/{name}", "depends_on": deps})
        rate, err, p99, cpu = rng.uniform(20, 900), rng.uniform(0.05, 0.6), rng.uniform(40, 400), rng.uniform(15, 55)
        batch = rng.random() < 0.2
        context["baselines"][name] = {"request_rate_rps": round(rate, 1), "http_error_rate_pct": round(err, 2),
                                      "latency_p99_ms": round(p99), "cpu_util_pct": round(cpu)}
        for metric, base, wobble in (("request_rate_rps", rate, 0.08), ("http_error_rate_pct", err, 0.3),
                                     ("latency_p99_ms", p99, 0.1), ("cpu_util_pct", cpu, 0.1)):
            series = []
            for m in range(minutes + 1):
                at = start + timedelta(minutes=m)
                cycle = 1.6 if batch and at.minute < 6 and metric in ("cpu_util_pct", "latency_p99_ms") else 1.0
                series.append([_iso(at), round(max(0.0, base * cycle * (1 + rng.uniform(-wobble, wobble))), 3)])
            metrics.append({"metric": metric, "labels": {"service": name}, "points": series})
        noise = rng.sample(NOISE, 2)
        for m in range(minutes + 1):
            at = start + timedelta(minutes=m)
            for _ in range(2):
                logs.append({"ts": _iso(at + timedelta(seconds=rng.randint(0, 59))), "service": name, "level": "INFO",
                             "message": f"{rng.choice(['GET', 'POST'])} /api/{name.split('-')[0]}/{rng.randint(1, 9)} "
                                        f"{rng.choice([200, 200, 200, 201, 204])} in {rng.randint(3, 180)} ms", "labels": {}})
            for level, template in noise:
                if rng.random() < 0.25:  # a constant rate: the same before and after impact
                    msg = template.format(dep=rng.choice(deps or INFRA), ms=rng.randint(300, 2400),
                                          pct=rng.randint(30, 60), key=rng.choice(["sess", "cat", "usr", "ord"]))
                    logs.append({"ts": _iso(at + timedelta(seconds=rng.randint(0, 59))), "service": name,
                                 "level": level, "message": msg, "labels": {}})
    context["services"] += services

    deploys = [json.loads(line) for line in (world / "deployments.jsonl").read_text().splitlines() if line.strip()]
    next_id = max([d["id"] for d in deploys], default=0) + 1000
    comparisons = [json.loads(line) for line in (world / "comparisons.jsonl").read_text().splitlines() if line.strip()]
    changed = rng.sample([s["name"] for s in services if s["name"] not in INFRA], 4)
    offsets = [-60 * 50, -60 * 26, -60 * 7, -20]  # minutes before impact; the last one is a near-impact decoy
    for k, (name, off) in enumerate(zip(changed, offsets, strict=True)):
        at = impact + timedelta(minutes=off)
        ref = f"v{rng.randint(2, 9)}.{rng.randint(0, 30)}.{rng.randint(0, 9)}"
        deploys.append({"id": next_id + k, "service": name, "ref": ref, "sha": f"{rng.getrandbits(48):012x}",
                        "created_at": _iso(at), "creator": "ci-bot", "description": f"release {ref}",
                        "statuses": [{"state": "queued", "at": _iso(at)},
                                     {"state": "in_progress", "at": _iso(at + timedelta(minutes=1))},
                                     {"state": "success", "at": _iso(at + timedelta(minutes=6))}]})
        comparisons.append({"service": name, "base": f"{ref}-prev", "head": ref,
                            "files": [{"filename": "src/handlers/list.py", "status": "modified",
                                       "patch": "-    log.debug('listing %s', key)\n+    log.debug('listing %s (page %s)', key, page)"}],
                            "commits": [{"sha": f"{rng.getrandbits(28):07x}", "message": "Improve debug logging", "author": "dev"}]})
    flags = [json.loads(line) for line in (world / "flags.jsonl").read_text().splitlines() if line.strip()]
    flags.append({"flag": "new_wishlist_layout", "service": "wishlist" if "wishlist" in names else names[0],
                  "at": _iso(impact - timedelta(hours=5)), "action": "rollout", "rollout_percent": 50,
                  "actor": "release-bot", "note": "gradual rollout"})

    def write(name: str, rows: list[dict]) -> None:
        (world / name).write_text("".join(json.dumps(r) + "\n" for r in rows))

    existing = lambda name: [json.loads(line) for line in (world / name).read_text().splitlines() if line.strip()]  # noqa: E731
    write("metrics.jsonl", existing("metrics.jsonl") + metrics)
    write("logs.jsonl", sorted(existing("logs.jsonl") + logs, key=lambda r: r["ts"]))
    write("deployments.jsonl", deploys)
    write("comparisons.jsonl", comparisons)
    write("flags.jsonl", flags)
    (world / "context.json").write_text(json.dumps(context, indent=2))
    truth = json.loads((ROOT / "ground_truth" / f"{src.name}.json").read_text())
    (ROOT / "ground_truth" / f"{sid}.json").write_text(json.dumps(truth | {"scenario": sid}, indent=2))
    return out


def main(args: list[str]) -> None:
    names = args or sorted(p.name for p in (ROOT / "scenarios").iterdir() if p.name.startswith("sc-"))
    for name in names:
        out = scale(ROOT / "scenarios" / name, random.Random(f"scale-{name}"))
        lines = sum(1 for _ in (out / "world" / "logs.jsonl").open())
        print(f"{out.name}: {lines} log lines, {len(json.loads((out / 'world' / 'context.json').read_text())['services'])} services")


if __name__ == "__main__":
    main(sys.argv[1:])
