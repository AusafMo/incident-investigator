"""Task DAG, hypotheses board, triage and snapshots."""

import json

import pytest

from incident_investigator.domain.graph import InvestigationState, Task, TaskStatus
from incident_investigator.domain.hypotheses import HypothesisStatus
from incident_investigator.domain.incident import Mode
from incident_investigator.domain.ledger import GateError
from incident_investigator.domain.taxonomy import FaultCategory
from tests.domain.factories import evidence, incident, label


def test_triage_mode_follows_the_error_signature():
    assert incident("QueuePool limit reached").mode == Mode.HYPOTHESIS_FIRST
    assert incident(None).mode == Mode.SURVEY_FIRST


def test_tasks_release_when_dependencies_finish_even_if_they_failed():
    state = InvestigationState(incident())
    g = state.tasks
    a = g.add(Task(id=g.new_id(1, "observability"), agent="observability", round=1, purpose="pool"))
    b = g.add(Task(id=g.new_id(1, "change"), agent="change", round=1, purpose="deploys"))
    c = g.add(Task(id=g.new_id(1, "reasoning"), agent="reasoning", round=1, purpose="rank", depends_on=[a.id, b.id]))
    assert {t.id for t in g.ready()} == {a.id, b.id}
    g.update(a.id, TaskStatus.DONE)
    g.update(b.id, TaskStatus.FAILED, error="timeout")
    assert [t.id for t in g.ready()] == [c.id]
    with pytest.raises(GateError, match="unknown tasks"):
        g.add(Task(id="T9-x-1", agent="x", round=9, purpose="p", depends_on=["T0-nope-1"]))


def test_board_rejects_duplicates_and_unknown_evidence():
    state = InvestigationState(incident())
    h = state.board.propose("Pool size cut in config", "payments-api", FaultCategory.CONFIG_CHANGE,
                            by="reasoning", round=1)
    with pytest.raises(GateError, match="already states"):
        state.board.propose("pool size cut in config", "payments-api", FaultCategory.CONFIG_CHANGE,
                            by="reasoning", round=1)
    with pytest.raises(GateError, match="UnknownEvidence"):
        state.board.label(label("ev:met-0001", h.id, +1, "direct", "strong"), known_evidence=set())
    state.board.set_status(h.id, HypothesisStatus.REFUTED)
    assert state.board.scored() == [h]


def test_snapshot_is_json_serialisable_and_edges_link_everything():
    state = InvestigationState(incident())
    state.ledger.register_evidence(evidence("ev:met-0057"))
    h = state.board.propose("Pool size cut in config", "payments-api", FaultCategory.CONFIG_CHANGE,
                            by="reasoning", round=1)
    state.board.label(label("ev:met-0057", h.id, +1, "direct", "strong"), set(state.ledger.evidence))
    fact = state.ledger.record_fact("Pool pinned at cap from 10:02", ["ev:met-0057"], by="obs", round=1)
    json.dumps(state.snapshot())
    assert ("ev:met-0057", "supports", h.id) in state.edges()
    assert (fact.id, "cites", "ev:met-0057") in state.edges()


def test_hypotheses_must_name_a_known_service():
    state = InvestigationState(incident())
    with pytest.raises(GateError, match="Unknown service 'payments DB'"):
        state.board.propose("Pool size cut in config", "payments DB", FaultCategory.CONFIG_CHANGE, by="reasoning",
                            round=1, known_services={"payments-api", "payments-db"})
