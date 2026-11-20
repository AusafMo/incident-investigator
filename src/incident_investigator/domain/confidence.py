"""Deterministic confidence: labels in, probabilities out. The model never writes a number.

    w(e,h) = sign · directness · strength · reliability(source) · completeness
    S(h)   = prior(family) + Σ w(e,h)
    P(h)   = exp(S(h)) / (Σ exp(S(j)) + exp(S_UNEXPLAINED))

The unexplained term keeps probability on "none of the above" when evidence is weak, which is what
makes an inconclusive verdict a natural outcome. Weights are fixed before any eval run.
"""

import math
from dataclasses import dataclass, field

from incident_investigator.domain.evidence import Completeness, Evidence
from incident_investigator.domain.hypotheses import (
    Directness,
    EvidenceLabel,
    Hypothesis,
    HypothesisStatus,
    Relation,
    Strength,
)
from incident_investigator.domain.taxonomy import Family

DIRECTNESS = {Directness.DIRECT: 1.0, Directness.CORRELATED: 0.6, Directness.TEMPORAL: 0.3}
STRENGTH = {Strength.STRONG: 1.0, Strength.MODERATE: 0.6, Strength.WEAK: 0.3}
COMPLETENESS = {Completeness.COMPLETE: 1.0, Completeness.PARTIAL: 0.6, Completeness.FAILED: 0.0}
PRIORS = {
    Family.CHANGE: 0.40,
    Family.DATA_PIPELINE: 0.30,
    Family.DEPENDENCY: 0.25,
    Family.SATURATION: 0.25,
    Family.RUNTIME_TRANSIENT: 0.25,
    Family.DEMAND_EXTERNAL: 0.25,
    Family.CODE_DEFECT: 0.15,
}
S_UNEXPLAINED = 0.5
P_THRESHOLD = 0.60
MARGIN_THRESHOLD = 0.25


def label_weight(label: EvidenceLabel, evidence: Evidence) -> float:
    sign = 1.0 if label.relation == Relation.SUPPORTS else -1.0
    return (sign * DIRECTNESS[label.directness] * STRENGTH[label.strength]
            * evidence.reliability * COMPLETENESS[evidence.completeness])


@dataclass
class ScoreRow:
    hypothesis_id: str
    prior: float
    score: float
    probability: float
    supporting: list[tuple[str, float]] = field(default_factory=list)
    contradicting: list[tuple[str, float]] = field(default_factory=list)


@dataclass
class ScoreBoard:
    rows: list[ScoreRow]
    unexplained: float
    margin: float

    @property
    def top(self) -> ScoreRow | None:
        return self.rows[0] if self.rows else None


def score(hypotheses: list[Hypothesis], labels: list[EvidenceLabel], evidence: dict[str, Evidence]) -> ScoreBoard:
    rows = {h.id: ScoreRow(h.id, PRIORS[h.family], PRIORS[h.family], 0.0) for h in hypotheses}
    for label in labels:
        row = rows.get(label.hypothesis_id)
        ev = evidence.get(label.evidence_id)
        if row is None or ev is None:
            continue
        w = label_weight(label, ev)
        row.score += w
        (row.supporting if w > 0 else row.contradicting).append((label.evidence_id, round(w, 4)))

    exps = {hid: math.exp(r.score) for hid, r in rows.items()}
    exp_u = math.exp(S_UNEXPLAINED)
    z = sum(exps.values()) + exp_u
    for hid, r in rows.items():
        r.probability = exps[hid] / z
    ordered = sorted(rows.values(), key=lambda r: (-r.probability, r.hypothesis_id))
    unexplained = exp_u / z
    margin = 0.0
    if ordered:
        runner_up = ordered[1].probability if len(ordered) > 1 else 0.0
        margin = ordered[0].probability - max(runner_up, unexplained)
    return ScoreBoard(rows=ordered, unexplained=unexplained, margin=margin)


MIN_COMPETITOR_P = 0.05


def untested_competitors(hypotheses: list[Hypothesis], labels: list[EvidenceLabel], board: ScoreBoard) -> list[str]:
    """Active hypotheses, other than the leader, that still matter (P >= 5%) but have no direct evidence."""
    direct = {l.hypothesis_id for l in labels if l.directness == Directness.DIRECT}
    p = {r.hypothesis_id: r.probability for r in board.rows}
    top_id = board.top.hypothesis_id if board.top else None
    return [h.id for h in hypotheses
            if h.id != top_id and h.status == HypothesisStatus.ACTIVE and h.id not in direct
            and p.get(h.id, 0.0) >= MIN_COMPETITOR_P]


@dataclass
class TerminationCheck:
    conclusive: bool
    checks: dict[str, bool]


def termination_check(board: ScoreBoard, *, open_blocking: int, untested: list[str],
                      critic_approved: bool) -> TerminationCheck:
    top = board.top
    checks = {
        f"P>={P_THRESHOLD:.2f}": bool(top and top.probability >= P_THRESHOLD),
        f"margin>={MARGIN_THRESHOLD:.2f}": board.margin >= MARGIN_THRESHOLD,
        "no_open_blocking_contradictions": open_blocking == 0,
        "no_untested_competitors": not untested,
        "critic_approved": critic_approved,
    }
    return TerminationCheck(conclusive=all(checks.values()), checks=checks)
