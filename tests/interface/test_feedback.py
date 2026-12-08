"""Human feedback: the API, what it may write into the knowledge base, and what it must never touch."""

import json
from pathlib import Path

import httpx
import pytest

from incident_investigator.application.feedback import ProtectedPathError, check_writable_kb, submit_feedback
from incident_investigator.application.service import investigate
from incident_investigator.domain.feedback import FeedbackIn
from incident_investigator.evaluation.candidates import export_corrections
from incident_investigator.infrastructure.knowledge.base import INVESTIGATIONS, describe_investigation
from incident_investigator.infrastructure.knowledge.store import JsonStore
from incident_investigator.interface.console.app import DEMO_RUNS, build_app
from tests.application.harness import offline_settings
from tests.application.test_orchestrator import factory, multi_routes
from tests.infrastructure.test_knowledge import REPORT_WITH_LESSON
from tests.worlds import write_world

MARKER = "zzfeedbackmarker"


async def finished_run(tmp_path, settings):
    """A real offline run (scripted agents) that names config_change on payments-api."""
    result = await investigate(write_world(tmp_path / "w"), settings, system="multi-agent", client_factory=factory(multi_routes()),
                               connector_timeout=0.05, knowledge="ephemeral")
    return result.run_id


def client(settings):
    app = build_app(settings)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://console")


async def test_feedback_is_stored_with_the_run_and_returned(tmp_path):
    settings = offline_settings(tmp_path)
    run_id = await finished_run(tmp_path, settings)
    async with client(settings) as c:
        empty = (await c.get(f"/api/runs/{run_id}/feedback")).json()
        saved = await c.post(f"/api/runs/{run_id}/feedback", json={"verdict": "partly", "by": "sam", "actual_cause": {
            "service": "payments-db", "category": "resource_exhaustion", "note": "disk filled"}})
        got = (await c.get(f"/api/runs/{run_id}/feedback")).json()
        bad = await c.post(f"/api/runs/{run_id}/feedback", json={"verdict": "maybe"})
        mixed = await c.post(f"/api/runs/{run_id}/feedback", json={"verdict": "correct", "actual_cause": {
            "service": "x", "category": "bad_deploy"}})
        unknown = await c.post("/api/runs/nope/feedback", json={"verdict": "correct"})
    assert empty["feedback"] is None and empty["accepts_feedback"] and "bad_deploy" in empty["categories"]
    assert saved.status_code == 200
    learning = saved.json()["feedback"]["learning"]
    assert not learning["written"] and "KB_DIR is not set" in learning["reason"]
    assert got["feedback"]["actual_cause"]["service"] == "payments-db" and got["feedback"]["by"] == "sam"
    assert json.loads((settings.runs_dir / run_id / "feedback.json").read_text())["verdict"] == "partly"
    assert bad.status_code == 422 and mixed.status_code == 422 and unknown.status_code == 404


async def test_unfinished_runs_and_recorded_runs_take_no_feedback(tmp_path):
    settings = offline_settings(tmp_path)
    live = settings.runs_dir / "r-live"
    live.mkdir(parents=True)
    (live / "events.jsonl").write_text("")
    recorded = next(p for p in sorted(DEMO_RUNS.iterdir()) if (p / "report.json").exists())
    async with client(settings) as c:
        unfinished = await c.post("/api/runs/r-live/feedback", json={"verdict": "correct"})
        info = (await c.get(f"/api/runs/{recorded.name}/feedback")).json()
        refused = await c.post(f"/api/runs/{recorded.name}/feedback", json={"verdict": "correct"})
    assert unfinished.status_code == 409
    assert not info["accepts_feedback"] and "read-only" in info["reason"]
    assert refused.status_code == 403 and not (recorded / "feedback.json").exists()


async def test_confirmed_and_corrected_answers_become_knowledge(tmp_path):
    settings = offline_settings(tmp_path).model_copy(update={"kb_dir": tmp_path / "kb"})
    run_id = await finished_run(tmp_path, settings)
    run_dir = settings.runs_dir / run_id
    store = JsonStore(tmp_path / "kb")

    fb = await submit_feedback(run_dir, FeedbackIn(verdict="correct", by="sam"), settings)
    doc = await store.find_one(INVESTIGATIONS, {"_id": f"feedback:{run_id}"})
    assert fb.learning.action == "confirmed" and doc["status"] == "human_confirmed"
    assert doc["root_cause"]["service"] == "payments-api" and doc["confirmed_by"] == "sam"
    assert "confirmed by a human" in describe_investigation(doc)

    fb = await submit_feedback(run_dir, FeedbackIn.model_validate({"verdict": "wrong", "actual_cause": {
        "service": "payments-db", "category": "resource_exhaustion", "note": MARKER}}), settings)
    doc = await store.find_one(INVESTIGATIONS, {"_id": f"feedback:{run_id}"})
    assert fb.learning.action == "corrected" and doc["status"] == "human_corrected"
    assert doc["root_cause"] == {"text": f"resource_exhaustion in payments-db: {MARKER}", "service": "payments-db",
                                 "category": "resource_exhaustion"}
    assert doc["model_root_cause"]["service"] == "payments-api" and doc["summary"].startswith("Corrected by a human")
    assert not doc["key_facts"]  # the run's facts argued for the wrong cause

    fb = await submit_feedback(run_dir, FeedbackIn(verdict="wrong"), settings)  # withdrawn, no cause given
    doc = await store.find_one(INVESTIGATIONS, {"_id": f"feedback:{run_id}"})
    assert fb.learning.action == "disputed" and doc["status"] == "disputed"


async def test_wrong_without_a_cause_teaches_nothing(tmp_path):
    settings = offline_settings(tmp_path).model_copy(update={"kb_dir": tmp_path / "kb"})
    run_id = await finished_run(tmp_path, settings)
    fb = await submit_feedback(settings.runs_dir / run_id, FeedbackIn(verdict="wrong"), settings)
    assert fb.learning.action == "none" and not fb.learning.written
    assert not await JsonStore(tmp_path / "kb").find(INVESTIGATIONS)


@pytest.mark.parametrize("target", ["data/ground_truth", "data/scenarios", "data", "runs/RUN/kb"])
async def test_feedback_never_writes_to_evaluation_data_or_seeded_kbs(tmp_path, target):
    settings = offline_settings(tmp_path)
    run_id = await finished_run(tmp_path, settings)
    kb_dir = settings.runs_dir / run_id / "kb" if target == "runs/RUN/kb" else Path(target)
    before = {p: p.stat().st_mtime_ns for p in kb_dir.rglob("*")} if kb_dir.exists() else {}
    with pytest.raises(ProtectedPathError):
        check_writable_kb(kb_dir, settings)
    fb = await submit_feedback(settings.runs_dir / run_id, FeedbackIn(verdict="correct"),
                               settings.model_copy(update={"kb_dir": kb_dir}))
    assert not fb.learning.written and "not written" in fb.learning.reason
    after = {p: p.stat().st_mtime_ns for p in kb_dir.rglob("*")} if kb_dir.exists() else {}
    assert after == before


async def test_evaluation_runs_never_see_feedback_written_knowledge(tmp_path):
    """Evaluation (knowledge="ephemeral") reads a per-run seeded copy, never KB_DIR, so feedback cannot leak into it."""
    settings = offline_settings(tmp_path).model_copy(update={"kb_dir": tmp_path / "kb"})
    run_id = await finished_run(tmp_path, settings)
    await submit_feedback(settings.runs_dir / run_id, FeedbackIn.model_validate({"verdict": "wrong", "actual_cause": {
        "service": "payments-db", "category": "resource_exhaustion", "note": f"{MARKER} pool exhaustion"}}), settings)
    assert await JsonStore(tmp_path / "kb").find_one(INVESTIGATIONS, {"status": "human_corrected"})

    result = await investigate(write_world(tmp_path / "w2"), settings, system="multi-agent", connector_timeout=0.05, knowledge="ephemeral",
                               client_factory=factory(multi_routes(reporter=REPORT_WITH_LESSON)))
    kb = result.ctx.data.history.kb
    assert kb.store.root.resolve() != (tmp_path / "kb").resolve() and kb.store.read_only
    seen = await kb.store.find(INVESTIGATIONS, limit=10_000)
    assert not any(d.get("source") == "human feedback" or MARKER in json.dumps(d) for d in seen)
    assert not any(MARKER in json.dumps(d) for d in await kb.similar(f"{MARKER} pool exhaustion", service="payments-api"))

    # A normal (persistent) run, by contrast, does recall it.
    live = await investigate(write_world(tmp_path / "w3"), settings, system="multi-agent", connector_timeout=0.05,
                             client_factory=factory(multi_routes(reporter=REPORT_WITH_LESSON)))
    recalled = await live.ctx.data.history.kb.similar(f"{MARKER} pool exhaustion", service="payments-api")
    assert any(d.get("status") == "human_corrected" for d in recalled)


async def test_export_writes_candidates_for_review_only(tmp_path):
    settings = offline_settings(tmp_path)
    run_id = await finished_run(tmp_path, settings)
    await submit_feedback(settings.runs_dir / run_id, FeedbackIn.model_validate({"verdict": "partly", "actual_cause": {
        "service": "payments-db", "category": "resource_exhaustion", "note": "disk filled"}}), settings)
    out = export_corrections(settings.runs_dir, tmp_path / "review")
    assert len(out) == 1
    truth = json.loads((out[0] / "ground_truth.json").read_text())
    shipped = json.loads(next(Path("data/ground_truth").glob("sc-*.json")).read_text())
    assert set(truth) == set(shipped)  # the evaluation schema, so a reviewer only fills in the blanks
    assert truth["root_cause"] == {"service": "payments-db", "category": "resource_exhaustion"}
    assert json.loads((out[0] / "incident.json").read_text())["id"] == "INC-TEST"
    with pytest.raises(ProtectedPathError):
        export_corrections(settings.runs_dir, Path("data/ground_truth"))


async def test_runs_refuse_a_knowledge_base_inside_evaluation_data(tmp_path):
    """Not only feedback: a normal run with KB_DIR pointing into data/ fails before creating or writing anything."""
    guarded = Path("data/scenarios/zz-kb-guard")
    settings = offline_settings(tmp_path).model_copy(update={"kb_dir": guarded})
    try:
        with pytest.raises(ProtectedPathError):
            await investigate(write_world(tmp_path / "w"), settings, system="multi-agent", client_factory=factory(multi_routes()),
                              connector_timeout=0.05)
        assert not guarded.exists() and not settings.runs_dir.exists()
    finally:
        if guarded.exists():
            import shutil
            shutil.rmtree(guarded)
