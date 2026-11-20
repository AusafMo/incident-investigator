"""The evidence gate and contradiction lifecycle."""

import pytest

from incident_investigator.domain.evidence import Completeness
from incident_investigator.domain.ledger import GateError, Ledger, ResolutionStatus
from tests.domain.factories import evidence


@pytest.fixture
def ledger():
    lg = Ledger()
    for eid in ("ev:met-0057", "ev:dep-0031", "ev:dep-0032", "ev:log-0193"):
        lg.register_evidence(evidence(eid))
    lg.register_evidence(evidence("ev:trc-0099", Completeness.FAILED))
    return lg


def test_fact_with_unknown_evidence_is_rejected_with_known_ids(ledger):
    with pytest.raises(GateError, match="UnknownEvidence: ev:met-0099") as exc:
        ledger.record_fact("Pool pinned at cap from 10:02", ["ev:met-0099"], by="reporter", round=1)
    assert "ev:met-0057" in str(exc.value)


def test_fact_needs_evidence_and_a_real_claim(ledger):
    with pytest.raises(GateError, match="No evidence ids"):
        ledger.record_fact("Pool pinned at cap from 10:02", [], by="reporter", round=1)
    with pytest.raises(GateError, match="too short"):
        ledger.record_fact("bad", ["ev:met-0057"], by="reporter", round=1)


def test_failed_call_cannot_support_a_fact(ledger):
    with pytest.raises(GateError, match="failed call"):
        ledger.record_fact("Spans show pool waits", ["ev:trc-0099"], by="observability", round=1)


def test_fact_ids_are_content_derived_and_idempotent(ledger):
    a = ledger.record_fact("Pool pinned at cap from 10:02", ["ev:met-0057"], by="obs", round=1)
    b = ledger.record_fact("Pool pinned at cap from 10:02", ["ev:met-0057"], by="reporter", round=2)
    assert a.id == b.id and len(ledger.facts) == 1


def test_inference_must_cite_recorded_facts(ledger):
    with pytest.raises(GateError, match="Unknown fact ids"):
        ledger.record_inference("The pool cut caused the errors", ["F-nope"], by="reasoning", round=1)
    fact = ledger.record_fact("Pool pinned at cap from 10:02", ["ev:met-0057"], by="obs", round=1)
    inf = ledger.record_inference("The pool cut caused the errors", [fact.id], by="reasoning", round=1)
    assert inf.fact_ids == [fact.id]


def test_assumption_must_say_how_to_verify(ledger):
    with pytest.raises(GateError, match="how_to_verify"):
        ledger.record_assumption("The change was unintentional", "", by="reporter", round=1)


def test_contradiction_needs_two_known_ids(ledger):
    with pytest.raises(GateError, match="at least two"):
        ledger.flag_contradiction("Deploy after errors", ["ev:dep-0031"], by="rec", round=1)


@pytest.mark.parametrize("status", [ResolutionStatus.EXPLAINED, ResolutionStatus.BOTH_TRUE_SCOPED])
def test_contradiction_resolutions_close_it(ledger, status):
    c = ledger.flag_contradiction("Errors start before deploy", ["ev:log-0193", "ev:dep-0031"], by="rec", round=1,
                                  blocking_for=["H1"])
    assert ledger.open_blocking_contradictions() == [c]
    ledger.resolve_contradiction(c.id, status, "Pipeline completion vs rollout start", by="rec",
                                 evidence_ids=["ev:dep-0032"])
    assert ledger.open_blocking_contradictions() == []


def test_one_side_wins_needs_a_winner_from_the_pair(ledger):
    c = ledger.flag_contradiction("Errors start before deploy", ["ev:log-0193", "ev:dep-0031"], by="rec", round=1)
    with pytest.raises(GateError, match="winner"):
        ledger.resolve_contradiction(c.id, ResolutionStatus.ONE_SIDE_WINS, "Logs are authoritative here", by="rec")
    ledger.resolve_contradiction(c.id, ResolutionStatus.ONE_SIDE_WINS, "Logs are authoritative here", by="rec",
                                 winner="ev:log-0193")
    assert c.winner == "ev:log-0193" and not c.is_open


def test_unresolved_stays_open_and_blocking(ledger):
    c = ledger.flag_contradiction("GC pauses vs sustained latency", ["ev:log-0193", "ev:met-0057"], by="rec",
                                  round=1, blocking_for=["H1"])
    ledger.resolve_contradiction(c.id, ResolutionStatus.UNRESOLVED, "Metrics unavailable to decide", by="rec")
    assert ledger.open_blocking_contradictions() == [c]
