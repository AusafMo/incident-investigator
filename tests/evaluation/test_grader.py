"""Grader scoring rules and the containment guarantees around ground truth."""

import json
import re
from pathlib import Path

import pytest

from incident_investigator.evaluation import grader
from incident_investigator.simulation.world import World

SRC = Path("src/incident_investigator")


def fake_run(tmp_path, *, verdict, root_cause=None, top=None, missing=(), facts=(), labels=(), evidence=None,
             summary="Summary."):
    run = tmp_path / "run"
    run.mkdir(parents=True)
    (run / "meta.json").write_text(json.dumps({"run_id": "r", "scenario": "case", "system": "multi-agent"}))
    hyps = [top] if top else []
    (run / "report.json").write_text(json.dumps({
        "verdict": verdict, "summary": summary, "root_cause": root_cause, "hypotheses": hyps, "facts": list(facts),
        "actions": [], "missing_evidence": list(missing), "not_checked": [], "termination_reason": "x"}))
    (run / "state.json").write_text(json.dumps({
        "evidence": evidence or {}, "labels": list(labels), "usage": {"tool_calls": 3, "wall_seconds": 12.0},
        "round": 1, "tasks": []}))
    (run / "events.jsonl").write_text(json.dumps({"type": "llm_usage", "payload": {
        "input_tokens": 100, "cached_tokens": 40, "output_tokens": 10}}) + "\n")
    return run


@pytest.fixture
def truth(monkeypatch):
    sheets = {}
    monkeypatch.setattr(grader, "load_truth", lambda name: sheets[name])
    return sheets


def rc(service, category, chain=("pool_size cut to 10", "pool saturates")):
    return {"service": service, "category": category, "causal_chain": list(chain)}


EVIDENCE = {"ev:cfg-11111111": {"kind": "config", "summary": "-pool_size: 50 +pool_size: 10", "query": {}},
            "ev:met-22222222": {"kind": "metrics", "summary": "db_pool_in_use pinned", "query": {}}}


def test_match_with_grounding_and_recall(tmp_path, truth):
    truth["case"] = {"verdict": "conclusive", "root_cause": {"service": "payments-api", "category": "config_change"},
                     "chain_keywords": ["pool_size", "saturat"],
                     "key_evidence": [{"kind": "config", "contains": "pool_size"}, {"kind": "logs", "contains": "x"}]}
    run = fake_run(tmp_path, verdict="conclusive", root_cause=rc("payments-api", "config_change"),
                   facts=[{"claim": "c", "evidence_ids": ["ev:cfg-11111111"]}], evidence=EVIDENCE,
                   summary="Cut by ev:cfg-11111111; also cites ev:met-99999999 which no tool returned.")
    g = grader.grade_run(run)
    assert (g.outcome, g.score, g.chain_coverage) == ("MATCH", 1.0, 1.0)
    assert g.grounding_precision == pytest.approx(2 / 3, abs=1e-3) and g.key_evidence_recall == 0.5
    assert (g.input_tokens, g.cached_tokens, g.model_calls) == (100, 40, 1)


def test_partial_for_wrong_service_or_unconcluded_right_answer(tmp_path, truth):
    truth["case"] = {"verdict": "conclusive", "root_cause": {"service": "pricing-svc", "category": "schema_change"},
                     "accept": [{"service": "analytics-etl", "category": "data_pipeline_failure"}]}
    assert grader.grade_run(fake_run(tmp_path, verdict="conclusive",
                                     root_cause=rc("analytics-etl", "schema_change"))).outcome == "PARTIAL"
    top = {"service": "pricing-svc", "category": "schema_change", "supporting": [], "contradicting": []}
    assert grader.grade_run(fake_run(tmp_path / "b", verdict="inconclusive", top=top)).outcome == "PARTIAL"
    assert grader.grade_run(fake_run(tmp_path / "c", verdict="conclusive",
                                     root_cause=rc("orders-api", "bad_deploy"))).outcome == "MISMATCH"


def test_inconclusive_and_no_incident_rules(tmp_path, truth):
    truth["case"] = {"verdict": "inconclusive", "missing_evidence_keywords": ["cpu"]}
    assert grader.grade_run(fake_run(tmp_path, verdict="inconclusive", missing=["node CPU steal"])).outcome == "PASS"
    assert grader.grade_run(fake_run(tmp_path / "b", verdict="inconclusive", missing=["more data"])).score == 0.5
    assert grader.grade_run(fake_run(tmp_path / "c", verdict="conclusive",
                                     root_cause=rc("search-api", "gc_pause"))).outcome == "FAIL"
    truth["case"] = {"verdict": "no_incident"}
    assert grader.grade_run(fake_run(tmp_path / "d", verdict="no_incident")).outcome == "PASS"


def test_only_the_grader_reads_ground_truth():
    # Only evaluation code may know where answers live; the world loader mentions it only to refuse it.
    offenders = [str(p) for p in SRC.rglob("*.py") if "ground_truth" in p.read_text()
                 and "evaluation" not in p.parts and p.name != "world.py"]
    assert offenders == []


def test_world_loader_refuses_ground_truth(tmp_path):
    vault = tmp_path / "ground_truth" / "x"
    vault.mkdir(parents=True)
    with pytest.raises(PermissionError):
        World.load(vault)


def test_prompts_carry_no_scenario_content():
    prompts = " ".join(p.read_text() for p in (SRC / "application" / "prompts").glob("*.md")).lower()
    scenario_terms = set()
    for d in Path("data/scenarios").iterdir():
        inc = json.loads((d / "incident.json").read_text())
        scenario_terms |= {inc["id"].lower()}
        ctx = json.loads((d / "world" / "context.json").read_text())
        scenario_terms |= {s["name"].lower() for s in ctx["services"]}
    leaked = sorted(t for t in scenario_terms if re.search(rf"\b{re.escape(t)}\b", prompts))
    assert leaked == []


def test_scenario_ids_are_opaque():
    for d in Path("data/scenarios").iterdir():
        assert re.fullmatch(r"(dev|sc|sx|hx|hy|hz|hv|hw)-\d{2}", d.name), d.name


def test_pre_registered_outcomes_separate_confidence_from_correctness():
    from incident_investigator.evaluation.grader import outcome_v2

    truth = {"verdict": "conclusive", "root_cause": {"service": "a", "category": "config_change"}, "accept": []}
    report = lambda verdict, svc, cat: {"verdict": verdict, "root_cause": {"service": svc, "category": cat},  # noqa: E731
                                        "hypotheses": [{"service": svc, "category": cat}]}
    assert outcome_v2(report("conclusive", "a", "config_change"), truth, "") == "MATCH"
    assert outcome_v2(report("conclusive", "a", "bad_deploy"), truth, "") == "SERVICE_ONLY"
    assert outcome_v2(report("conclusive", "b", "config_change"), truth, "") == "MISMATCH"
    assert outcome_v2(report("inconclusive", "a", "config_change") | {"root_cause": None}, truth, "") == "UNDECIDED_RIGHT"
    assert outcome_v2(report("inconclusive", "b", "dns_failure") | {"root_cause": None}, truth, "") == "UNDECIDED_WRONG"
