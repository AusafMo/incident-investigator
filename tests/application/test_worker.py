"""Workers share a queue; a run abandoned mid-way is resumed from its checkpoint by another worker."""

import asyncio
import json

from incident_investigator.application.worker import process_one, work
from incident_investigator.domain.taxonomy import Verdict
from incident_investigator.infrastructure.llm.scripted import call
from incident_investigator.infrastructure.queue import JsonFileQueue
from tests.application.harness import offline_settings, scripted
from tests.application.test_orchestrator import APPROVE, by_question, factory, multi_routes
from tests.worlds import write_world


async def test_two_workers_drain_the_queue(tmp_path):
    settings = offline_settings(tmp_path)
    q = JsonFileQueue(tmp_path / "queue")
    for i in range(3):
        world = write_world(tmp_path / f"w{i}")
        q.enqueue({"scenario": str(world), "run_id": f"job-{i}", "system": "multi-agent"})
    done = await asyncio.gather(*(work(q, settings, f"worker-{n}", lease=5, client_factory=factory(multi_routes()))
                                  for n in (1, 2)))
    assert sum(done) == 3 and q.counts()["done"] == 3


async def test_abandoned_run_resumes_from_its_checkpoint(tmp_path):
    settings = offline_settings(tmp_path)
    q = JsonFileQueue(tmp_path / "queue")
    q.enqueue({"scenario": str(write_world(tmp_path / "w")), "run_id": "job-resume", "system": "multi-agent"})
    critic = by_question({
        "round 1)": scripted(lambda m: call("submit_verdict", decision="challenge", target="H1", gap="not shown",
                                            question="Is payments-db query latency normal?", refutes_if="normal refutes H2",
                                            ask="observability")),
        "round 2)": APPROVE,
    })
    routes = multi_routes(critic=critic)
    run_dir = settings.runs_dir / "job-resume"

    # Worker A runs until the round-2 checkpoint is written, then dies (no renewal, no completion).
    worker_a = asyncio.create_task(process_one(q, settings, "worker-a", lease=0.3, client_factory=factory(routes)))
    while not ((run_dir / "checkpoint.json").exists()
               and json.loads((run_dir / "checkpoint.json").read_text())["state"]["round"] == 1):
        await asyncio.sleep(0.01)
    worker_a.cancel()
    await asyncio.gather(worker_a, return_exceptions=True)
    facts_before = {f["id"] for f in json.loads((run_dir / "checkpoint.json").read_text())["state"]["facts"]}
    await asyncio.sleep(0.4)  # lease expires

    result = await process_one(q, settings, "worker-b", lease=5, client_factory=factory(routes))
    assert result.report.verdict == Verdict.CONCLUSIVE and result.ctx.state.round == 2
    assert facts_before <= set(result.ctx.state.ledger.facts)
    events = [json.loads(line) for line in (run_dir / "events.jsonl").read_text().splitlines()]
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))
    resumed = [e for e in events if e["type"] == "run_resumed"]
    assert resumed and resumed[0]["payload"]["worker"] == "worker-b" and resumed[0]["payload"]["round"] == 2
    job = json.loads(next((tmp_path / "queue" / "done").glob("*.json")).read_text())
    assert [h["event"] for h in job["history"]] == ["claimed", "lease expired", "claimed", "completed"]
