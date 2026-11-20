"""The confidence function reproduces the blueprint walkthrough numbers exactly."""

import pytest

from incident_investigator.domain.confidence import score, termination_check, untested_competitors
from incident_investigator.domain.evidence import Completeness
from incident_investigator.domain.taxonomy import FaultCategory as F
from tests.domain.factories import evidence, hyp, label

PARTIAL = Completeness.PARTIAL


def run(hyps, labels, partial=()):
    ids = {l.evidence_id for l in labels}
    ev = {i: evidence(i, PARTIAL if i in partial else Completeness.COMPLETE) for i in ids}
    return score(hyps, labels, ev)


A_HYPS = [hyp("H1", F.CONFIG_CHANGE), hyp("H2", F.RESOURCE_EXHAUSTION), hyp("H3", F.DEPENDENCY_OUTAGE),
          hyp("H4", F.CODE_DEFECT)]
A_ROUND1 = [
    label("ev:dep-0032", "H1", +1, "temporal", "strong"), label("ev:dep-0032", "H4", +1, "temporal", "moderate"),
    label("ev:cfg-0008", "H1", +1, "direct", "strong"), label("ev:met-0057", "H1", +1, "correlated", "strong"),
    label("ev:met-0057", "H2", +1, "correlated", "moderate"), label("ev:met-0057", "H3", +1, "correlated", "moderate"),
    label("ev:met-0057", "H4", +1, "correlated", "weak"), label("ev:met-0061", "H3", -1, "direct", "strong"),
    label("ev:trc-0012", "H1", +1, "correlated", "moderate"), label("ev:trc-0012", "H2", -1, "correlated", "moderate"),
]
A_ROUND2 = [
    label("ev:met-0072", "H2", -1, "direct", "strong"), label("ev:met-0073", "H1", +1, "direct", "moderate"),
    label("ev:met-0073", "H4", -1, "correlated", "moderate"), label("ev:log-0201", "H4", -1, "correlated", "moderate"),
]


def test_walkthrough_a_rises_from_066_to_079_after_round_two():
    r1 = run(A_HYPS, A_ROUND1, partial={"ev:trc-0012"})
    r2 = run(A_HYPS, A_ROUND1 + A_ROUND2, partial={"ev:trc-0012"})
    assert r1.top.hypothesis_id == r2.top.hypothesis_id == "H1"
    assert r1.top.probability == pytest.approx(0.66, abs=0.005)
    assert r2.top.probability == pytest.approx(0.79, abs=0.005)


def test_walkthrough_b_ends_at_092():
    hyps = [hyp("H1", F.FEATURE_FLAG), hyp("H2", F.DATA_PIPELINE_FAILURE), hyp("H3", F.DEMAND_CHANGE),
            hyp("H4", F.DATA_PIPELINE_FAILURE)]
    labels = [
        label("ev:met-0310", "H3", -1, "correlated", "moderate"), label("ev:flg-0021", "H1", +1, "temporal", "weak"),
        label("ev:tkt-0450", "H1", +1, "correlated", "weak"), label("ev:inc-1980", "H4", +1, "correlated", "weak"),
        label("ev:dep-0412", "H2", +1, "temporal", "weak"), label("ev:met-0322", "H1", -1, "direct", "strong"),
        label("ev:met-0322", "H3", -1, "direct", "strong"), label("ev:met-0322", "H2", +1, "correlated", "moderate"),
        label("ev:met-0323", "H3", -1, "direct", "moderate"), label("ev:log-0577", "H2", +1, "direct", "strong"),
        label("ev:log-0578", "H4", -1, "direct", "strong"), label("ev:web-0003", "H2", +1, "correlated", "moderate"),
        label("ev:cfg-0115", "H2", +1, "direct", "strong"), label("ev:dep-0413", "H2", +1, "temporal", "strong"),
        label("ev:met-0331", "H2", +1, "direct", "strong"), label("ev:flg-0024", "H1", -1, "direct", "moderate"),
    ]
    board = run(hyps, labels)
    assert board.top.hypothesis_id == "H2"
    assert board.top.probability == pytest.approx(0.92, abs=0.005)


def test_walkthrough_c_stays_level_with_unexplained_and_is_inconclusive():
    hyps = [hyp("H1", F.GC_PAUSE), hyp("H2", F.NOISY_NEIGHBOUR), hyp("H3", F.NOISY_NEIGHBOUR, service="index")]
    labels = [
        label("ev:log-0902", "H1", +1, "correlated", "moderate"), label("ev:log-0903", "H3", +1, "temporal", "moderate"),
        label("ev:inc-2033", "H2", +1, "correlated", "weak"), label("ev:inc-2101", "H1", +1, "correlated", "weak"),
    ]
    board = run(hyps, labels, partial={"ev:log-0902", "ev:log-0903"})
    assert board.top.probability == pytest.approx(0.27, abs=0.005)
    assert board.unexplained == pytest.approx(0.27, abs=0.005)
    check = termination_check(board, open_blocking=1, untested=untested_competitors(hyps, labels, board),
                              critic_approved=False)
    assert not check.conclusive


def test_conclusive_needs_every_check():
    board = run(A_HYPS, A_ROUND1 + A_ROUND2, partial={"ev:trc-0012"})
    untested = untested_competitors(A_HYPS, A_ROUND1 + A_ROUND2, board)
    assert untested == []
    assert termination_check(board, open_blocking=0, untested=untested, critic_approved=True).conclusive
    assert not termination_check(board, open_blocking=0, untested=untested, critic_approved=False).conclusive
    assert not termination_check(board, open_blocking=1, untested=untested, critic_approved=True).conclusive


def test_round_one_has_an_untested_competitor():
    # Mirrors the walkthrough: H2 has no direct evidence after round one, so the critic must block.
    board = run(A_HYPS, A_ROUND1, partial={"ev:trc-0012"})
    assert "H2" in untested_competitors(A_HYPS, A_ROUND1, board)


def test_failed_evidence_carries_no_weight():
    hyps = [hyp("H1", F.CONFIG_CHANGE)]
    labels = [label("ev:cfg-0001", "H1", +1, "direct", "strong")]
    failed = score(hyps, labels, {"ev:cfg-0001": evidence("ev:cfg-0001", Completeness.FAILED)})
    assert failed.rows[0].score == pytest.approx(0.40)


def test_repeated_evidence_from_one_source_has_diminishing_returns():
    hyps = [hyp("H1", F.CONFIG_CHANGE)]
    one = run(hyps, [label("ev:met-0001", "H1", +1, "direct", "strong")])
    three = run(hyps, [label(f"ev:met-000{i}", "H1", +1, "direct", "strong") for i in (1, 2, 3)])
    # 0.9 + 0.45 + 0.225: the second and third metric add half and a quarter, not a full 0.9 each.
    assert three.rows[0].score - one.rows[0].score == pytest.approx(0.675)
