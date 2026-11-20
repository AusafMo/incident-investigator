"""The console API serves scenarios, runs, events (as JSON and SSE) and the page."""

import json

import httpx

from incident_investigator.config import Settings
from incident_investigator.interface.console.app import build_app


def make_run(root, run_id="r1"):
    d = root / run_id
    d.mkdir(parents=True)
    events = [{"run_id": run_id, "seq": i, "type": t, "agent": "orchestrator", "at": "2026-11-20T10:00:00Z",
               "payload": {"phase": "survey", "round": 1} if t == "phase_changed" else {}}
              for i, t in enumerate(["run_started", "phase_changed", "run_terminated"])]
    (d / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (d / "meta.json").write_text(json.dumps({"incident_id": "INC-1", "system": "multi-agent"}))
    (d / "report.json").write_text(json.dumps({"verdict": "inconclusive", "root_cause": None}))


async def test_console_api(tmp_path):
    make_run(tmp_path / "runs")
    app = build_app(Settings(_env_file=None, runs_dir=tmp_path / "runs"))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://console") as client:
        page = await client.get("/")
        runs = (await client.get("/api/runs")).json()
        events = (await client.get("/api/runs/r1/events")).json()
        stream = await client.get("/api/runs/r1/stream")
        scenarios = (await client.get("/api/scenarios")).json()
        missing = await client.get("/api/runs/nope/events")
        others = [await client.get(u) for u in ("/drawing", "/classic", "/static/core.js", "/static/icons/prometheus.svg")]
    assert "<title>Incident Investigator</title>" in page.text
    assert all(r.status_code == 200 for r in others)
    assert not any(s["name"].startswith("hx-") for s in scenarios)  # held-out worlds are never offered
    assert runs[0]["run_id"] == "r1" and runs[0]["verdict"] == "inconclusive"
    assert [e["type"] for e in events] == ["run_started", "phase_changed", "run_terminated"]
    assert stream.text.count("event: event") == 3 and "event: end" in stream.text
    assert {s["name"] for s in scenarios} >= {"dev-01", "dev-02", "dev-03"}
    assert missing.status_code == 404
