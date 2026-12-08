"""Feedback API: a human says whether a run's answer was right, and what the cause really was.

    GET  /api/runs/{run_id}/feedback   the saved feedback, and whether this run accepts any
    POST /api/runs/{run_id}/feedback   {verdict: correct|wrong|partly, actual_cause?: {service, category, note}, by?}

Recorded runs shipped with the project are read-only (they are part of the repository), so they take no feedback.
"""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from incident_investigator.application.feedback import get_feedback, submit_feedback
from incident_investigator.config import Settings
from incident_investigator.domain.feedback import FeedbackIn
from incident_investigator.domain.taxonomy import FaultCategory

RECORDED = "Recorded runs ship with the project and are read-only, so they take no feedback."


def make_router(settings: Settings, recorded_root: Path) -> APIRouter:
    router = APIRouter()

    def locate(run_id: str) -> tuple[Path, bool]:
        """The run's folder, and whether it is one of the recorded (read-only) runs."""
        if ".." in run_id or "/" in run_id or "\\" in run_id:
            raise HTTPException(404, f"unknown run {run_id}")
        for root, recorded in ((settings.runs_dir, False), (recorded_root, True)):
            if (root / run_id / "events.jsonl").exists():
                return root / run_id, recorded
        raise HTTPException(404, f"unknown run {run_id}")

    def shadow(run_dir: Path) -> bool:
        meta = run_dir / "meta.json"
        return meta.exists() and json.loads(meta.read_text()).get("report_mode") == "shadow"

    @router.get("/api/runs/{run_id}/feedback")
    async def read(run_id: str) -> dict:
        run_dir, recorded = locate(run_id)
        finished = (run_dir / "report.json").exists()
        return {"run_id": run_id, "feedback": None if recorded else get_feedback(run_dir),
                "accepts_feedback": finished and not recorded, "recorded": recorded, "finished": finished,
                "reason": RECORDED if recorded else None if finished else "The run has not finished yet.",
                "kb_enabled": settings.kb_dir is not None, "shadow": shadow(run_dir),
                "categories": [c.value for c in FaultCategory]}

    @router.post("/api/runs/{run_id}/feedback")
    async def write(run_id: str, body: FeedbackIn) -> dict:
        run_dir, recorded = locate(run_id)
        if recorded:
            raise HTTPException(403, RECORDED)
        if not (run_dir / "report.json").exists():
            raise HTTPException(409, "The run has not finished yet; feedback is taken on the final report.")
        if body.actual_cause is not None and body.verdict == "correct":
            raise HTTPException(422, "actual_cause is only for 'wrong' or 'partly'.")
        feedback = await submit_feedback(run_dir, body, settings)
        return {"run_id": run_id, "feedback": feedback.model_dump(mode="json"), "kb_enabled": settings.kb_dir is not None}

    return router
