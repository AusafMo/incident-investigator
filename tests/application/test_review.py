"""The daily review summarises recent runs from their logs, and posts to the review channel."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from incident_investigator.application.review import collect, parse_since, post_review, to_markdown
from incident_investigator.config import Settings
from incident_investigator.simulation.local_server import serve_locally
from incident_investigator.simulation.upstreams import SlackSink, slack_app

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def run(root, run_id, *, hours_ago, verdict="conclusive", feedback=None, results=(), finished=True, mode="on_call",
        faults=True, batch=None):
    d = root / run_id
    d.mkdir(parents=True)
    events = [("tool_called", {"tool": "scan_metrics", "connector": "prometheus"})]
    events += [("tool_result", {"tool": "scan_metrics", "connector": "prometheus", "status": s}) for s in results]
    if faults:
        events += [("tool_retry", {"tool": "scan_metrics", "attempt": 1}), ("circuit_opened", {"tool": "scan_metrics"})]
    events += [("llm_usage", {"input_tokens": 1000, "output_tokens": 100}),
               ("run_terminated", {"usage": {"tool_calls": len(results), "wall_seconds": 60}})]
    (d / "events.jsonl").write_text("".join(json.dumps({"run_id": run_id, "seq": i, "type": t, "payload": p,
                                                        "at": NOW.isoformat()}) + "\n" for i, (t, p) in enumerate(events)))
    (d / "meta.json").write_text(json.dumps({"title": f"title {run_id}", "system": "multi-agent", "report_mode": mode,
                                             "started_at": (NOW - timedelta(hours=hours_ago)).isoformat(),
                                             **({"batch": batch} if batch else {})}))
    if finished:
        rc = {"service": "api", "category": "bad_deploy", "causal_chain": ["x"]} if verdict == "conclusive" else None
        (d / "report.json").write_text(json.dumps({"verdict": verdict, "root_cause": rc}))
    if feedback:
        (d / "feedback.json").write_text(json.dumps(feedback))


def test_review_counts_flags_and_costs(tmp_path):
    root = tmp_path / "runs"
    run(root, "a", hours_ago=2, results=["NO_DATA", "NO_DATA", "OK"], mode="shadow", feedback={
        "verdict": "wrong", "actual_cause": {"service": "db", "category": "resource_exhaustion", "note": "disk full"}})
    run(root, "b", hours_ago=5, verdict="inconclusive", results=["NO_DATA", "ERROR"])
    run(root, "c", hours_ago=1, finished=False)
    run(root, "old", hours_ago=48, verdict="inconclusive", results=["ERROR"] * 5)
    run(root, "eval-1", hours_ago=3, verdict="inconclusive", results=["ERROR"] * 5, batch="nightly")
    review = collect(root, parse_since("24h"), now=NOW)
    text = to_markdown(review)
    assert [r["run_id"] for r in review.runs] == ["a", "b", "c"]
    assert "**Runs:** 3 (2 finished, 1 unfinished, 1 in shadow mode)" in text
    assert "conclusive 1, inconclusive 1, no_incident 0" in text and "wrong 1, none 1" in text
    assert "said bad deploy in api; wrong, actually resource exhaustion in db (disk full)" in text
    assert "- `b` title b" in text and "old" not in text and "eval-1" not in text
    assert "1 evaluation batch runs in this window are not included." in text
    prom = review.sources["prometheus"]
    assert (prom.calls, prom.no_data, prom.errors, prom.retries, prom.circuit_opens) == (5, 3, 1, 3, 3) and prom.flagged
    assert "- prometheus: 5 calls in 2 runs" in text
    assert review.model_calls == 3 and review.input_tokens == 3000 and "3,300 tokens" in text


def test_a_few_empty_answers_are_not_flagged(tmp_path):
    run(tmp_path, "a", hours_ago=1, results=["NO_DATA", "OK", "OK", "OK"], faults=False)
    review = collect(tmp_path, parse_since("1d"), now=NOW)
    assert not review.sources["prometheus"].flagged and "returning nothing (0)" in to_markdown(review)


def test_empty_window_and_bad_durations(tmp_path):
    assert "No runs in this window." in to_markdown(collect(tmp_path / "missing", parse_since("90m"), now=NOW))
    with pytest.raises(ValueError):
        parse_since("yesterday")


async def test_post_goes_to_the_review_channel_in_slack_format():
    sink = SlackSink()
    settings = Settings(_env_file=None, slack_bot_token="xoxb-test", slack_channel_id="C-ONCALL",
                        slack_shadow_channel_id="C-REVIEWERS")
    async with serve_locally(slack_app(sink)) as url:
        said = await post_review("**Runs:** 3\n", settings, base_url=f"{url}/api/")
    assert sink.messages[0]["channel"] == "C-REVIEWERS" and sink.messages[0]["text"] == "*Runs:* 3\n"
    assert "review channel" in said
    assert "Not posted" in await post_review("x", Settings(_env_file=None))
