"""A run queue with leases, stubbed on the local filesystem.

Jobs live as JSON files under pending/, leased/, done/ and failed/. Every state change happens under one
exclusive file lock, so several worker processes on one host can share the queue safely. A lease that is not
renewed expires; the next claim hands the job to another worker, which resumes the run from its checkpoint.

Contract for a multi-host deployment (same methods): Redis streams with consumer groups, SQS with visibility
timeouts, or a Postgres table claimed with `SELECT ... FOR UPDATE SKIP LOCKED`.
"""

import fcntl
import json
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

STATES = ("pending", "leased", "done", "failed")


class JsonFileQueue:
    def __init__(self, root: Path, *, max_attempts: int = 3, clock=time.time) -> None:
        self.root = root
        self.max_attempts = max_attempts
        self.clock = clock
        for s in STATES:
            (root / s).mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with (self.root / ".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def _path(self, state: str, job_id: str) -> Path:
        return self.root / state / f"{job_id}.json"

    @staticmethod
    def _read(path: Path) -> dict[str, Any]:
        return json.loads(path.read_text())

    def _move(self, job: dict[str, Any], src: str, dst: str) -> None:
        self._path(dst, job["job_id"]).write_text(json.dumps(job, indent=1))
        self._path(src, job["job_id"]).unlink()

    def enqueue(self, payload: dict[str, Any], *, job_id: str | None = None) -> str:
        with self._locked():
            counter = self.root / ".seq"
            seq = int(counter.read_text()) + 1 if counter.exists() else 1
            counter.write_text(str(seq))
            # Strict FIFO: time, then a sequence number taken under the lock.
            job_id = job_id or f"{int(self.clock() * 1000):013d}-{seq:08d}-{uuid.uuid4().hex[:4]}"
            job = {"job_id": job_id, "payload": payload, "attempts": 0, "enqueued_at": self.clock(), "history": []}
            self._path("pending", job_id).write_text(json.dumps(job, indent=1))
        return job_id

    def claim(self, worker: str, *, lease_seconds: float) -> dict[str, Any] | None:
        """Oldest pending job, or a leased job whose lease expired. Returns it leased to `worker`."""
        now = self.clock()
        with self._locked():
            expired = [p for p in sorted((self.root / "leased").glob("*.json")) if self._read(p)["lease_until"] < now]
            candidates = [(p, "leased") for p in expired] + [(p, "pending") for p in sorted((self.root / "pending").glob("*.json"))]
            for path, state in candidates:
                job = self._read(path)
                if job["attempts"] >= self.max_attempts:
                    job["history"].append({"at": now, "event": "gave up", "worker": job.get("worker")})
                    self._move(job, state, "failed")
                    continue
                if state == "leased":
                    job["history"].append({"at": now, "event": "lease expired", "worker": job.get("worker")})
                job.update(worker=worker, lease_until=now + lease_seconds, attempts=job["attempts"] + 1)
                job["history"].append({"at": now, "event": "claimed", "worker": worker})
                if state == "pending":
                    self._move(job, "pending", "leased")
                else:
                    path.write_text(json.dumps(job, indent=1))
                return job
        return None

    def renew(self, job_id: str, worker: str, *, lease_seconds: float) -> bool:
        with self._locked():
            path = self._path("leased", job_id)
            if not path.exists():
                return False
            job = self._read(path)
            if job["worker"] != worker:
                return False  # the lease was lost to another worker
            job["lease_until"] = self.clock() + lease_seconds
            path.write_text(json.dumps(job, indent=1))
            return True

    def complete(self, job_id: str, worker: str, result: dict[str, Any]) -> bool:
        with self._locked():
            path = self._path("leased", job_id)
            if not path.exists() or self._read(path)["worker"] != worker:
                return False
            job = self._read(path)
            job.update(result=result, finished_at=self.clock())
            job["history"].append({"at": self.clock(), "event": "completed", "worker": worker})
            self._move(job, "leased", "done")
            return True

    def fail(self, job_id: str, worker: str, error: str) -> None:
        """Return the job to pending (it will resume from its checkpoint), or to failed after max attempts."""
        with self._locked():
            path = self._path("leased", job_id)
            if not path.exists() or self._read(path)["worker"] != worker:
                return
            job = self._read(path)
            job["history"].append({"at": self.clock(), "event": f"failed: {error[:200]}", "worker": worker})
            self._move(job, "leased", "failed" if job["attempts"] >= self.max_attempts else "pending")

    def counts(self) -> dict[str, int]:
        return {s: len(list((self.root / s).glob("*.json"))) for s in STATES}
