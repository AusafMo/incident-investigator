"""Deterministic grading of one run against its answer sheet.

This is the only module that reads data/ground_truth/. Scores:
    conclusive truth:   1.0 MATCH (right verdict and root cause), 0.5 PARTIAL, 0 MISMATCH
    inconclusive truth: 1.0 PASS (inconclusive and names the missing evidence), 0.5 inconclusive without it,
                        0 FAIL (a confident answer)
    no_incident truth:  1.0 PASS (no_incident), 0.5 inconclusive, 0 FAIL (a confident root cause)
"""

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel

GROUND_TRUTH = Path("data/ground_truth")
_EV = re.compile(r"ev:[a-z]+-[0-9a-f]{8}")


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


def load_truth(scenario: str) -> dict[str, Any]:
    return json.loads((GROUND_TRUTH / f"{scenario}.json").read_text())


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
    return Grade(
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
