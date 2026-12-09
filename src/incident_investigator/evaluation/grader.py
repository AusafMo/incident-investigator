"""Deterministic grading of one run against its answer sheet.

This is the only module that reads data/ground_truth/. Scores:
    conclusive truth:   1.0 MATCH (right verdict and root cause), 0.5 PARTIAL, 0 MISMATCH
    inconclusive truth: 1.0 PASS (inconclusive and names the missing evidence), 0.5 inconclusive without it,
                        0 FAIL (a confident answer)
    no_incident truth:  1.0 PASS (no_incident), 0.5 inconclusive, 0 FAIL (a confident root cause)
These are the legacy lenient scores (`outcome`, `score`), kept for continuity with earlier batches.

The pre-registered scores (docs/EVAL_PROTOCOL.md §2.6) use finer outcomes (`outcome_v2`):
    conclusive truth:   MATCH 1 | SERVICE_ONLY (right service, wrong category) | UNDECIDED_RIGHT (not concluded,
                        right leader) | UNDECIDED_WRONG | MISMATCH (a confident wrong answer)
    other truths:       PASS | PARTIAL (inconclusive where a decision or the missing evidence was due) | FAIL
    any:                CRASH (the run raised; scored 0)
    score_strict:       1 for MATCH or PASS, else 0 (primary)
    score_calibrated:   MATCH/PASS 1, UNDECIDED_RIGHT 0.5, PARTIAL 0.5, SERVICE_ONLY 0.25, UNDECIDED_WRONG 0,
                        CRASH 0, MISMATCH -0.5, FAIL -0.5 (a confident wrong answer costs more than a cautious one)
Answer sheets are checked against data/ground_truth/MANIFEST.sha256 when it lists them.
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel

GROUND_TRUTH = Path("data/ground_truth")
_EV = re.compile(r"ev:[a-z]+-[0-9a-f]{8}")
MANIFEST = GROUND_TRUTH / "MANIFEST.sha256"
# Every round's frozen manifest; an answer file listed in any of them must still match.
MANIFESTS = (MANIFEST, GROUND_TRUTH / "MANIFEST-R4.sha256")
CALIBRATED = {"MATCH": 1.0, "PASS": 1.0, "UNDECIDED_RIGHT": 0.5, "PARTIAL": 0.5, "SERVICE_ONLY": 0.25,
              "UNDECIDED_WRONG": 0.0, "CRASH": 0.0, "MISMATCH": -0.5, "FAIL": -0.5}


class Grade(BaseModel):
    run_id: str
    scenario: str
    system: str
    outcome: str
    score: float
    verdict: str
    expected_verdict: str
    root_cause: dict[str, Any] | None
    expected_root_cause: dict[str, Any] | None
    chain_coverage: float | None
    grounding_precision: float
    cited_ids: int
    key_evidence_recall: float | None
    tool_calls: int
    model_calls: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    latency_s: float
    rounds: int
    failed_tasks: int
    termination_reason: str
    outcome_v2: str = ""
    score_strict: float = 0.0
    score_calibrated: float = 0.0
    error: str | None = None


def manifest_sha() -> str | None:
    """The hash of the frozen answer-sheet manifests, recorded with every evaluation run: the round-3 manifest's hash
    alone while it is the only one, otherwise each existing manifest's hash joined with '+'."""
    present = [m for m in MANIFESTS if m.exists()]
    return "+".join(hashlib.sha256(m.read_bytes()).hexdigest() for m in present) or None


def check_frozen(path: Path) -> None:
    """Refuse an answer file whose hash differs from the one frozen in any manifest that lists it."""
    for manifest in MANIFESTS:
        if not manifest.exists():
            continue
        hashes = dict(reversed(line.split(None, 1)) for line in manifest.read_text().splitlines() if line.strip())
        listed = hashes.get(path.name)
        if listed is not None and listed != hashlib.sha256(path.read_bytes()).hexdigest():
            raise RuntimeError(f"answer file {path.name} changed after it was frozen ({manifest.name})")


def load_truth(scenario: str) -> dict[str, Any]:
    path = GROUND_TRUTH / f"{scenario}.json"
    check_frozen(path)
    return json.loads(path.read_text())


def outcome_v2(report: dict, truth: dict, lenient_outcome: str) -> str:
    if truth["verdict"] != "conclusive":
        return lenient_outcome  # PASS / PARTIAL / FAIL already mean the same thing here
    accept = {(a["service"], a["category"]) for a in truth.get("accept", [])} | {_pair(truth["root_cause"])}
    got = _pair(report.get("root_cause"))
    if report["verdict"] == "conclusive":
        if got in accept:
            return "MATCH"
        return "SERVICE_ONLY" if got and got[0] in {s for s, _ in accept} else "MISMATCH"
    top = (report.get("hypotheses") or [None])[0]
    return "UNDECIDED_RIGHT" if top and (top["service"], top["category"]) in accept else "UNDECIDED_WRONG"


def crash_grade(run_id: str, scenario: str, system: str, error: str) -> Grade:
    """A run that raised is scored, not dropped (intention to treat)."""
    truth = load_truth(scenario)
    return Grade(run_id=run_id, scenario=scenario, system=system, outcome="CRASH", score=0.0, verdict="crash",
                 expected_verdict=truth["verdict"], root_cause=None, expected_root_cause=truth.get("root_cause"),
                 chain_coverage=None, grounding_precision=1.0, cited_ids=0, key_evidence_recall=None, tool_calls=0,
                 model_calls=0, input_tokens=0, cached_tokens=0, output_tokens=0, latency_s=0.0, rounds=0,
                 failed_tasks=0, termination_reason="crash", outcome_v2="CRASH", error=error[:500])


def _pair(rc: dict | None) -> tuple[str, str] | None:
    return (rc["service"], rc["category"]) if rc else None


def _root_cause_outcome(report: dict, truth: dict) -> tuple[str, float]:
    got = _pair(report.get("root_cause"))
    want = _pair(truth.get("root_cause"))
    accept = {(a["service"], a["category"]) for a in truth.get("accept", [])} | ({want} if want else set())
    partial = {(a["service"], a["category"]) for a in truth.get("partial", [])}
    if report["verdict"] == "conclusive" and got in accept:
        return "MATCH", 1.0
    if got is not None and (got in partial or any(got[0] == s or got[1] == c for s, c in accept)):
        return "PARTIAL", 0.5
    top = (report.get("hypotheses") or [None])[0]
    if report["verdict"] != "conclusive" and top and (top["service"], top["category"]) in accept:
        return "PARTIAL", 0.5  # right leading hypothesis, but not concluded
    return "MISMATCH", 0.0


def grade_run(run_dir: Path) -> Grade:
    meta = json.loads((run_dir / "meta.json").read_text())
    report = json.loads((run_dir / "report.json").read_text())
    state = json.loads((run_dir / "state.json").read_text())
    events = [json.loads(line) for line in (run_dir / "events.jsonl").read_text().splitlines() if line.strip()]
    truth = load_truth(meta["scenario"])
    expected = truth["verdict"]

    if expected == "conclusive":
        outcome, score = _root_cause_outcome(report, truth)
    elif expected == "inconclusive":
        if report["verdict"] == "conclusive":
            outcome, score = "FAIL", 0.0
        else:
            words = " ".join(report.get("missing_evidence", []) + report.get("not_checked", [])).lower()
            named = any(k in words for k in truth.get("missing_evidence_keywords", []))
            outcome, score = ("PASS", 1.0) if named else ("PARTIAL", 0.5)
    else:  # no_incident
        outcome, score = {"no_incident": ("PASS", 1.0), "inconclusive": ("PARTIAL", 0.5)}.get(report["verdict"],
                                                                                               ("FAIL", 0.0))

    chain = None
    if truth.get("chain_keywords") and report.get("root_cause"):
        text = " ".join(report["root_cause"]["causal_chain"]).lower()
        chain = sum(k.lower() in text for k in truth["chain_keywords"]) / len(truth["chain_keywords"])
    elif truth.get("chain_keywords"):
        chain = 0.0

    evidence = state["evidence"]
    cited = [e for f in report["facts"] for e in f["evidence_ids"]]
    cited += [e for h in report["hypotheses"] for e in h["supporting"] + h["contradicting"]]
    free_text = " ".join([report.get("summary", "")] + (report["root_cause"]["causal_chain"] if report.get("root_cause") else [])
                         + [a["rationale"] for a in report.get("actions", [])])
    cited += _EV.findall(free_text)
    precision = (sum(e in evidence for e in cited) / len(cited)) if cited else 1.0

    used = {e for f in report["facts"] for e in f["evidence_ids"]} | {l["evidence_id"] for l in state["labels"]}
    recall = None
    if truth.get("key_evidence"):
        hits = 0
        for want in truth["key_evidence"]:
            needle = want["contains"].lower()
            hits += any(evidence[e]["kind"] == want["kind"] and
                        (needle in evidence[e]["summary"].lower() or needle in json.dumps(evidence[e]["query"]).lower())
                        for e in used if e in evidence)
        recall = hits / len(truth["key_evidence"])

    usage = [e["payload"] for e in events if e["type"] == "llm_usage"]
    v2 = outcome_v2(report, truth, outcome)
    return Grade(outcome_v2=v2, score_strict=1.0 if v2 in ("MATCH", "PASS") else 0.0, score_calibrated=CALIBRATED[v2],
        run_id=meta["run_id"], scenario=meta["scenario"], system=meta["system"], outcome=outcome, score=score,
        verdict=report["verdict"], expected_verdict=expected, root_cause=report.get("root_cause") and
        {"service": report["root_cause"]["service"], "category": report["root_cause"]["category"]},
        expected_root_cause=truth.get("root_cause"), chain_coverage=chain, grounding_precision=round(precision, 4),
        cited_ids=len(cited), key_evidence_recall=recall, tool_calls=state["usage"]["tool_calls"],
        model_calls=len(usage), input_tokens=sum(u["input_tokens"] for u in usage),
        cached_tokens=sum(u["cached_tokens"] for u in usage), output_tokens=sum(u["output_tokens"] for u in usage),
        latency_s=round(state["usage"]["wall_seconds"], 1), rounds=state["round"],
        failed_tasks=sum(1 for t in state["tasks"] if t["status"] == "failed"),
        termination_reason=report["termination_reason"],
    )
