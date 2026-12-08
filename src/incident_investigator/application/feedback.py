"""Human feedback on finished runs, and the one place it may become knowledge.

The learning boundary:

- Feedback itself is always stored next to the run (runs/<id>/feedback.json).
- Only a confirmed cause ("correct" on a run that named one) or a corrected one ("wrong"/"partly" with the actual
  cause) is written, and only into the operator's own knowledge base (KB_DIR). With KB_DIR unset nothing is learned.
- Never written: anything under data/ (ground truth, scenarios, ITBench worlds, recorded demo runs) or a run's
  scenario-seeded knowledge base (runs/<id>/kb). A KB_DIR pointing at one of those is refused.
- Evaluation never reads KB_DIR (it always uses a per-run read-only copy), so feedback cannot leak into scores.
- Corrections reach the evaluation set only through `export_corrections`, which writes candidate files for a human
  to review and refuses to write under data/.
"""

import json
from pathlib import Path
from typing import Any

from incident_investigator.config import Settings
from incident_investigator.domain.feedback import Feedback, FeedbackIn, Learning
from incident_investigator.infrastructure.knowledge.base import KnowledgeBase
from incident_investigator.infrastructure.knowledge.store import JsonStore
from incident_investigator.infrastructure.run_store import read_events, read_feedback, write_feedback

# Repo data that only humans change: ground truth, scenario worlds, real-telemetry worlds, recorded runs. Checked
# relative to the working directory (how the CLI and console find it) and to this checkout.
PROTECTED = (Path("data"), Path(__file__).resolve().parents[3] / "data")


class ProtectedPathError(ValueError):
    """A write was aimed at evaluation data or a scenario-seeded knowledge base."""


def _inside(path: Path, root: Path) -> bool:
    path, root = path.resolve(), root.resolve()
    return path == root or root in path.parents


def check_writable_kb(kb_dir: Path, settings: Settings) -> None:
    """Refuse a knowledge base inside repo data, or one of the per-run seeded copies under runs/<id>/kb."""
    if any(_inside(kb_dir, root) for root in PROTECTED):
        raise ProtectedPathError(f"KB_DIR {kb_dir} is inside data/, which holds evaluation data; not written")
    resolved, runs = kb_dir.resolve(), settings.runs_dir.resolve()
    if runs in resolved.parents and "kb" in resolved.relative_to(runs).parts[1:]:
        raise ProtectedPathError(f"KB_DIR {kb_dir} is a run's scenario-seeded knowledge base; not written")


def check_writable_out(out: Path) -> None:
    if any(_inside(out, root) for root in PROTECTED):
        raise ProtectedPathError(f"{out} is inside data/; export to a review folder and copy cases in by hand")


def run_incident(run_dir: Path) -> dict[str, Any]:
    """The incident as the run saw it (from its first event), falling back to meta."""
    for event in read_events(run_dir)[:3]:
        if event.type == "run_started" and event.payload.get("incident"):
            return event.payload["incident"]
    meta = json.loads((run_dir / "meta.json").read_text()) if (run_dir / "meta.json").exists() else {}
    return {"id": meta.get("incident_id"), "title": meta.get("title", "")}


async def submit_feedback(run_dir: Path, body: FeedbackIn, settings: Settings) -> Feedback:
    """Store the feedback next to the run, then learn from it if the boundary allows."""
    report = json.loads((run_dir / "report.json").read_text())
    feedback = Feedback(run_id=run_dir.name, **body.model_dump())
    feedback.learning = await _learn(run_dir, feedback, report, settings)
    write_feedback(run_dir, feedback.model_dump(mode="json"))
    return feedback


async def _learn(run_dir: Path, feedback: Feedback, report: dict, settings: Settings) -> Learning:
    if settings.kb_dir is None:
        return Learning(reason="KB_DIR is not set, so feedback is stored with the run only and nothing is learned.")
    try:
        check_writable_kb(settings.kb_dir, settings)
    except ProtectedPathError as exc:
        return Learning(reason=str(exc))
    kb = KnowledgeBase(JsonStore(settings.kb_dir))
    action = await kb.record_feedback(run_id=run_dir.name, incident=run_incident(run_dir), report=report,
                                      verdict=feedback.verdict,
                                      actual_cause=feedback.actual_cause.model_dump(mode="json") if feedback.actual_cause else None,
                                      by=feedback.by)
    reasons = {
        "confirmed": "The confirmed cause was added to the knowledge base; later runs see it as confirmed by a human.",
        "corrected": "The actual cause was added to the knowledge base; later runs see it as corrected by a human.",
        "disputed": "No cause to learn; this run's earlier knowledge-base entries are now marked wrong.",
        "none": "No cause to learn (the run named none, or the feedback gave none); nothing was written.",
    }
    return Learning(written=action in ("confirmed", "corrected", "disputed"), action=action, reason=reasons[action])


def get_feedback(run_dir: Path) -> dict | None:
    return read_feedback(run_dir)


# --- export: corrected cases as candidate evaluation cases, for a human to review ------------------------------------
def export_corrections(runs_dir: Path, out: Path) -> list[Path]:
    """One folder per corrected run: a ground-truth stub in the evaluation schema, the incident, and where it came from.

    Never added to the evaluation set: a reviewer has to build the scenario world and copy the files in by hand.
    """
    check_writable_out(out)
    written = []
    for run_dir in sorted(p for p in runs_dir.iterdir() if p.is_dir()) if runs_dir.exists() else []:
        fb = read_feedback(run_dir)
        if not fb or fb.get("verdict") not in ("wrong", "partly") or not fb.get("actual_cause"):
            continue
        report = json.loads((run_dir / "report.json").read_text()) if (run_dir / "report.json").exists() else {}
        incident, cause, rc = run_incident(run_dir), fb["actual_cause"], report.get("root_cause") or {}
        case = out / f"candidate-{run_dir.name}"
        case.mkdir(parents=True, exist_ok=True)
        truth = {"scenario": case.name, "verdict": "conclusive",
                 "root_cause": {"service": cause["service"], "category": cause["category"]},
                 "accept": [], "partial": [], "chain_keywords": [], "key_evidence": [],
                 "distractors": ([f"{rc['category']} in {rc['service']} (the run's answer)"] if rc else []),
                 "missing_evidence_keywords": [], "notes": cause.get("note", "")}
        (case / "ground_truth.json").write_text(json.dumps(truth, indent=2) + "\n")
        (case / "incident.json").write_text(json.dumps(incident, indent=2) + "\n")
        (case / "source.json").write_text(json.dumps({
            "run_id": run_dir.name, "feedback": fb,
            "run_answer": {"verdict": report.get("verdict"), "root_cause": rc or None},
            "status": "candidate: not part of any evaluation set until a person reviews it, builds the scenario world "
                      "(telemetry, changes, context) and fills chain_keywords and key_evidence"}, indent=2) + "\n")
        written.append(case)
    return written
