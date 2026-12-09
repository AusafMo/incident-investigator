"""scripts/outage.py counts provider failures from error logs only (EVAL_PROTOCOL_R3 §3)."""

import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("outage", Path(__file__).parents[2] / "scripts" / "outage.py")
outage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outage)


def run_dir(tmp_path: Path, events: list[dict], failures: list[dict]) -> Path:
    d = tmp_path / "run"
    d.mkdir()
    (d / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (d / "state.json").write_text(json.dumps({"failures": failures}))
    return d


def failed(error: str) -> dict:
    return {"type": "agent_failed", "agent": "critic", "payload": {"error": error}}


def test_provider_errors_count_on_both_paths(tmp_path):
    # runtime path: AGENT_FAILED event, the error wrapped with only its message
    assert outcome(tmp_path / "a", [failed("_TaskFailed: RateLimitError: Error code: 429 - rate limited")], [])
    assert outcome(tmp_path / "b", [failed("_TaskFailed: Error code: 503 - upstream unavailable")], [])
    # in-process path: the baseline records the failure in state.json
    assert outcome(tmp_path / "c", [], [{"what": "investigator", "error": "APIConnectionError: Connection error."}])


def test_other_failures_do_not_count(tmp_path):
    assert not outcome(tmp_path / "a", [failed("ended without submit_report; nudging once: APIError in the logs")], [])
    assert not outcome(tmp_path / "b", [failed("TimeoutError: ")], [])  # the runtime's own per-task limit
    assert not outcome(tmp_path / "c", [], [{"what": "query_logs", "error": "ConnectError: upstream refused"}])
    assert not outcome(tmp_path / "d", [{"type": "tool_result", "payload": {"text": "RateLimitError in app logs"}}], [])


def test_a_context_length_error_is_the_arms_failure_not_an_outage(tmp_path):
    msg = ("_TaskFailed: BadRequestError: Error code: 400 - {'error': {'message': \"This model's maximum context "
           "length is 1048576 tokens\", 'code': 'context_length_exceeded'}}")
    assert not outcome(tmp_path / "a", [failed(msg)], [])
    assert outcome(tmp_path / "b", [failed("_TaskFailed: BadRequestError: Error code: 400 - invalid tool schema")], [])


def test_a_crash_counts(tmp_path):
    (tmp_path / "x").mkdir()
    assert outage.hit(tmp_path / "x", {"outcome": "CRASH"}) == "crash"


def outcome(path: Path, events: list[dict], failures: list[dict]) -> str | None:
    path.mkdir(parents=True)
    return outage.hit(run_dir(path, events, failures), {"outcome": "MATCH"})
