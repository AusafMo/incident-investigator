"""Corrected runs as candidate evaluation cases, for a person to review. Never added to the evaluation set here.

    investigator feedback export --out DIR

One folder per run a human marked "wrong" or "partly" with the actual cause: a ground-truth stub in the same schema
as data/ground_truth/*.json, the incident as the run saw it, and where it came from. A reviewer builds the scenario
world (telemetry, changes, context), fills the evidence fields, and copies the case in by hand.
"""

import json
from pathlib import Path

from incident_investigator.application.feedback import check_writable_out, run_incident
from incident_investigator.infrastructure.run_store import read_feedback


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
