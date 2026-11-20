"""A small scenario world for connector and upstream tests (not one of the eval scenarios)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

T0 = datetime(2026, 11, 20, 9, 50, tzinfo=UTC)


def at(minutes: int) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def write_world(root: Path, faults: list[dict] | None = None) -> Path:
    scenario = root / "scenario-test"
    world = scenario / "world"
    world.mkdir(parents=True)
    (scenario / "incident.json").write_text(json.dumps({
        "id": "INC-TEST", "title": "Checkout payment failures", "description": "Customers see payment failed",
        "severity": "SEV2", "declared_at": at(15), "impact_started_at": at(12),
        "affected_services": ["payments-api"], "error_signature": "QueuePool limit of size 10 overflow 0 reached",
    }))
    (world / "context.json").write_text(json.dumps({
        "services": [
            {"name": "payments-api", "owner": "payments", "tier": 1, "repo": "example/payments-api",
             "depends_on": ["payments-db", "psp-gateway"]},
            {"name": "payments-db", "owner": "data", "tier": 1, "repo": "example/payments-db", "depends_on": []},
            {"name": "psp-gateway", "owner": "payments", "tier": 1, "repo": "example/psp-gateway", "depends_on": []},
            {"name": "web-checkout", "owner": "web", "tier": 1, "repo": "example/web-checkout",
             "depends_on": ["payments-api"]},
        ],
        "slos": {"payments-api": "99.9% of charges succeed"},
        "baselines": {"payments-api": {"db_pool_in_use": 4.5, "psp_latency_p99_ms": 450}},
        "runbooks": {"payments-api": "Check pool saturation, then PSP latency."},
    }))

    def jsonl(name, rows):
        (world / name).write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    pool = [[at(m), 4.0 if m < 12 else 10.0] for m in range(0, 41)]
    psp = [[at(m), 420.0] for m in range(0, 41)]
    jsonl("metrics.jsonl", [
        {"metric": "db_pool_in_use", "labels": {"service": "payments-api"}, "points": pool},
        {"metric": "psp_latency_p99_ms", "labels": {"service": "payments-api"}, "points": psp},
    ])
    logs = [{"ts": at(12 + i // 4), "service": "payments-api", "level": "ERROR",
             "message": f"PoolTimeoutError: QueuePool limit of size 10 overflow 0 reached, request {1000 + i}"}
            for i in range(40)]
    logs += [{"ts": at(m), "service": "payments-api", "level": "INFO", "message": "charge ok"} for m in range(0, 12)]
    jsonl("logs.jsonl", logs)
    jsonl("spans.jsonl", [
        {"trace_id": f"t{i}", "span_id": f"s{i}", "ts": at(13), "service": "payments-api", "operation": "POST /charge",
         "duration_ms": 30000.0, "status": "error", "attributes": {"wait": "pool.acquire"}} for i in range(10)])
    jsonl("deployments.jsonl", [
        {"id": 31, "service": "payments-api", "ref": "v2.14.0", "sha": "a1b2c3d4e5f6", "created_at": at(10),
         "description": "release v2.14.0",
         "statuses": [{"state": "in_progress", "at": at(11)}, {"state": "success", "at": at(19)}]},
        {"id": 30, "service": "payments-api", "ref": "v2.13.2", "sha": "9f8e7d6c5b4a", "created_at": at(-600),
         "statuses": [{"state": "success", "at": at(-590)}]},
    ])
    jsonl("comparisons.jsonl", [
        {"service": "payments-api", "base": "v2.13.2", "head": "v2.14.0",
         "files": [{"filename": "config/db.yaml", "patch": "@@ -3 +3 @@\n-pool_size: 50\n+pool_size: 10"}],
         "commits": [{"sha": "a1b2c3d", "message": "tune db settings", "author": "dev"}]},
    ])
    jsonl("flags.jsonl", [{"flag": "new_checkout_ui", "service": "web-checkout", "at": at(-120), "action": "rollout",
                           "rollout_percent": 20}])
    jsonl("tickets.jsonl", [{"id": "SUP-1", "title": "Payment failed at checkout", "body": "EU customer saw an error",
                             "created_at": at(14), "labels": ["payments"]}])
    jsonl("incidents.jsonl", [{"id": "INC-0900", "title": "Payments pool exhaustion", "date": "2026-01-10T10:00:00Z",
                               "services": ["payments-api"], "summary": "pool saturated under load",
                               "root_cause": "slow queries held connections"}])
    (world / "faults.json").write_text(json.dumps(faults or []))
    return scenario
