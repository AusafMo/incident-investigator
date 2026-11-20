"""Fleet scans, fuzzy service search and Kubernetes object tools."""

import json

from incident_investigator.domain.evidence import ToolStatus
from incident_investigator.infrastructure.connectors.registry import build_data_plane
from incident_investigator.infrastructure.knowledge.base import KnowledgeBase
from incident_investigator.infrastructure.knowledge.store import JsonStore
from incident_investigator.simulation.upstreams import asgi_transports, build_upstreams, repo_map
from incident_investigator.simulation.world import World
from tests.worlds import at, write_world

WINDOW = {"start": at(-30), "end": at(40)}


async def plane(tmp_path):
    scenario = write_world(tmp_path / "w")
    (scenario / "world" / "objects.jsonl").write_text("".join(json.dumps(o) + "\n" for o in [
        {"kind": "Deployment", "name": "payments-api", "at": at(-60),
         "spec": {"containers": [{"name": "app", "env": {"DB_POOL_SIZE": "50"}}]}},
        {"kind": "Deployment", "name": "payments-api", "at": at(11),
         "spec": {"containers": [{"name": "app", "env": {"DB_POOL_SIZE": "10"}}]}},
    ]))
    world = World.load(scenario)
    kb = KnowledgeBase(JsonStore(tmp_path / "kb"))
    await kb.sync_from_world(world)
    up = build_upstreams(world, timeout_delay=0.2)
    return build_data_plane(base_urls=up.base_urls, repos=repo_map(world), transports=asgi_transports(up),
                            timeout=0.05, store_dir=tmp_path / "s", kb=kb)


async def test_scans_rank_where_things_changed(tmp_path):
    p = await plane(tmp_path)
    metrics = await p.metrics.scan_metrics(**WINDOW, pivot=at(12))
    errors = await p.logs.scan_errors(**WINDOW, pivot=at(12))
    await p.aclose()
    first_metric = metrics.evidence.summary.splitlines()[1]
    assert "payments-api db_pool_in_use" in first_metric and "4 -> 10" in first_metric
    assert errors.evidence.summary.splitlines()[1].startswith("  payments-api: 0 -> 40")


async def test_fuzzy_service_search(tmp_path):
    p = await plane(tmp_path)
    found = await p.context.find_services("payment")
    typo = await p.context.find_services("paymnets-db")
    await p.aclose()
    assert "payments-api" in found.evidence.summary and "payments-db" in found.evidence.summary
    assert typo.evidence.summary.startswith("payments-db")


async def test_kubernetes_describe_and_changes(tmp_path):
    p = await plane(tmp_path)
    obj = await p.kubernetes.describe_object("Deployment", "payments-api")
    changes = await p.kubernetes.object_changes(**WINDOW)
    missing = await p.kubernetes.describe_object("Deployment", "nope")
    await p.aclose()
    assert "containers[app].env.DB_POOL_SIZE: 10" in obj.evidence.summary
    assert "- containers[app].env.DB_POOL_SIZE: 50" in changes.evidence.summary
    assert "+ containers[app].env.DB_POOL_SIZE: 10" in changes.evidence.summary
    assert missing.status == ToolStatus.NO_DATA
