"""The knowledge store (Mongo-shaped JSON stub), the knowledge base, and run write-back."""

import pytest

from incident_investigator.application.service import investigate
from incident_investigator.infrastructure.knowledge.base import INVESTIGATIONS, LESSONS, KnowledgeBase
from incident_investigator.infrastructure.knowledge.store import JsonStore, ReadOnlyStoreError
from incident_investigator.simulation.world import World
from tests.application.harness import offline_settings, scripted
from tests.application.test_orchestrator import factory, multi_routes
from tests.worlds import write_world
from incident_investigator.infrastructure.llm.scripted import call


async def test_store_filters_updates_and_search(tmp_path):
    store = JsonStore(tmp_path)
    await store.insert_one("items", {"_id": "a", "service": "api", "tags": ["db", "pool"], "n": 3, "meta": {"tier": 1}})
    await store.insert_one("items", {"_id": "b", "service": "web", "tags": ["cdn"], "n": 7, "meta": {"tier": 2}})
    assert [d["_id"] for d in await store.find("items", {"tags": "pool"})] == ["a"]
    assert [d["_id"] for d in await store.find("items", {"n": {"$gte": 5}})] == ["b"]
    assert [d["_id"] for d in await store.find("items", {"meta.tier": {"$in": [1, 3]}})] == ["a"]
    assert await store.update_one("items", {"_id": "a"}, {"$set": {"n": 4}, "$push": {"tags": "cache"}}) == 1
    assert (await store.find_one("items", {"_id": "a"}))["tags"] == ["db", "pool", "cache"]
    assert await store.update_one("items", {"_id": "c"}, {"$set": {"service": "jobs"}}, upsert=True) == 1
    hits = await store.search("items", "pool cache problems", fields=["tags", "service"])
    assert [h["_id"] for h in hits] == ["a"]
    with pytest.raises(ValueError, match="duplicate"):
        await store.insert_one("items", {"_id": "a"})


async def test_read_only_store_refuses_writes_and_instances_share_data(tmp_path):
    writer, reader = JsonStore(tmp_path), JsonStore(tmp_path, read_only=True)
    await writer.insert_one("items", {"_id": "x"})
    assert await reader.find_one("items", {"_id": "x"})  # another instance (or process) sees the write
    with pytest.raises(ReadOnlyStoreError):
        await reader.insert_one("items", {"_id": "y"})


async def test_sync_and_similar(tmp_path):
    kb = KnowledgeBase(JsonStore(tmp_path))
    world = World.load(write_world(tmp_path / "w"))
    await kb.sync_from_world(world)
    await kb.sync_from_world(world)  # idempotent
    assert (await kb.service("payments-api"))["baselines"]["db_pool_in_use"] == 4.5
    assert {s["name"] for s in await kb.topology("payments-api")} >= {"payments-db", "web-checkout"}
    similar = await kb.similar("pool exhaustion", service="payments-api")
    assert similar[0]["incident_id"] == "INC-0900" and similar[0]["status"] == "historical"


REPORT_WITH_LESSON = scripted(lambda m: call(
    "submit_report", summary="v2.14.0 cut the DB pool from 50 to 10.", verdict="conclusive",
    causal_chain=["pool_size cut to 10", "pool saturates", "charges time out"],
    lessons=[{"service": "payments-api", "lesson": "Check db_pool_max against pool usage before anything else."}]))


async def test_runs_write_back_and_later_runs_recall_them(tmp_path):
    settings = offline_settings(tmp_path).model_copy(update={"kb_dir": tmp_path / "kb"})
    routes = multi_routes(reporter=REPORT_WITH_LESSON)
    result = await investigate(write_world(tmp_path / "w"), settings, system="multi-agent", client_factory=factory(routes),
                               connector_timeout=0.05)
    store = JsonStore(tmp_path / "kb")
    saved = await store.find_one(INVESTIGATIONS, {"_id": "INC-TEST"})
    assert saved["status"] == "known_cause" and saved["root_cause"]["category"] == "config_change"
    assert (await store.find(LESSONS, {"service": "payments-api"}))[0]["lesson"].startswith("Check db_pool_max")

    recall = await result.ctx.data.history.kb.similar("checkout payment failures pool", service="payments-api")
    assert any(d["_id"] == "INC-TEST" for d in recall)


async def test_evaluation_runs_never_write_to_the_knowledge_base(tmp_path):
    settings = offline_settings(tmp_path).model_copy(update={"kb_dir": tmp_path / "kb"})
    await investigate(write_world(tmp_path / "w"), settings, system="multi-agent", client_factory=factory(multi_routes(reporter=REPORT_WITH_LESSON)),
                      connector_timeout=0.05, knowledge="ephemeral")
    assert not (tmp_path / "kb" / "investigations.json").exists()
