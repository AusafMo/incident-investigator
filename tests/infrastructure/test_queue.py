"""The file-backed run queue: claims, leases, expiry, retries."""

from incident_investigator.infrastructure.queue import JsonFileQueue


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_claim_renew_complete(tmp_path):
    q = JsonFileQueue(tmp_path, clock=Clock())
    first, second = q.enqueue({"n": 1}), q.enqueue({"n": 2})
    a = q.claim("w1", lease_seconds=30)
    b = q.claim("w2", lease_seconds=30)
    assert (a["job_id"], b["job_id"]) == (first, second) and q.claim("w3", lease_seconds=30) is None
    assert q.renew(first, "w1", lease_seconds=30) and not q.renew(first, "w2", lease_seconds=30)
    assert q.complete(first, "w1", {"ok": True}) and not q.complete(second, "w1", {})
    assert q.counts() == {"pending": 0, "leased": 1, "done": 1, "failed": 0}


def test_expired_lease_moves_to_another_worker(tmp_path):
    clock = Clock()
    q = JsonFileQueue(tmp_path, clock=clock)
    job_id = q.enqueue({"n": 1})
    q.claim("w1", lease_seconds=10)
    clock.now += 11
    taken = q.claim("w2", lease_seconds=10)
    assert taken["job_id"] == job_id and taken["worker"] == "w2" and taken["attempts"] == 2
    assert not q.renew(job_id, "w1", lease_seconds=10)  # w1 lost the lease
    assert [h["event"] for h in taken["history"]] == ["claimed", "lease expired", "claimed"]


def test_failures_retry_then_give_up(tmp_path):
    clock = Clock()
    q = JsonFileQueue(tmp_path, clock=clock, max_attempts=2)
    job_id = q.enqueue({"n": 1})
    q.claim("w1", lease_seconds=10)
    q.fail(job_id, "w1", "boom")
    assert q.counts()["pending"] == 1
    q.claim("w1", lease_seconds=10)
    q.fail(job_id, "w1", "boom again")
    assert q.counts() == {"pending": 0, "leased": 0, "done": 0, "failed": 1}
