"""A queue worker: claims investigation jobs, keeps its lease alive, resumes abandoned runs.

Run several of these (processes or hosts) against one queue. Each run has one owner at a time; if a worker
dies, its lease expires and the next claim resumes the run from its last round checkpoint.
"""

import asyncio
import logging
from pathlib import Path

from incident_investigator.application.agents.runtime import ClientFactory
from incident_investigator.application.service import RunResult, investigate
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.infrastructure.queue import JsonFileQueue

log = logging.getLogger(__name__)


async def _keep_lease(queue: JsonFileQueue, job_id: str, worker: str, lease: float, lost: asyncio.Event) -> None:
    while True:
        await asyncio.sleep(lease / 3)
        if not queue.renew(job_id, worker, lease_seconds=lease):
            lost.set()
            return


async def process_one(queue: JsonFileQueue, settings: Settings, worker: str, *, lease: float = 60.0,
                      client_factory: ClientFactory | None = None) -> RunResult | None:
    job = queue.claim(worker, lease_seconds=lease)
    if job is None:
        return None
    p = job["payload"]
    resume = job["attempts"] > 1
    log.info("%s claimed %s (attempt %d%s)", worker, job["job_id"], job["attempts"], ", resuming" if resume else "")
    lost = asyncio.Event()
    keeper = asyncio.create_task(_keep_lease(queue, job["job_id"], worker, lease, lost))
    runner = {}
    if p.get("system") == "single-agent":
        from incident_investigator.application.baseline import run_single_agent
        runner = {"runner": run_single_agent}
    try:
        result = await investigate(Path(p["scenario"]), settings, system=p.get("system", "multi-agent"),
                                   run_id=p["run_id"], caps=BudgetCaps(**p.get("caps", {})), resume=resume,
                                   worker=worker, client_factory=client_factory, **runner)
    except Exception as exc:
        queue.fail(job["job_id"], worker, f"{type(exc).__name__}: {exc}")
        raise
    finally:
        keeper.cancel()
    if lost.is_set():
        log.warning("%s lost the lease on %s; another worker owns it now", worker, job["job_id"])
        return result
    queue.complete(job["job_id"], worker, {"verdict": str(result.report.verdict), "run_dir": str(result.run_dir)})
    return result


async def work(queue: JsonFileQueue, settings: Settings, worker: str, *, lease: float = 60.0, forever: bool = False,
               poll: float = 2.0, client_factory: ClientFactory | None = None) -> int:
    done = 0
    while True:
        try:
            result = await process_one(queue, settings, worker, lease=lease, client_factory=client_factory)
        except Exception:
            log.exception("%s: job failed and was returned to the queue", worker)
            continue
        if result is None:
            if not forever:
                return done
            await asyncio.sleep(poll)
            continue
        done += 1
