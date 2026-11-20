"""Hypotheses and the labels that relate evidence to them.

An agent labels a pair with relation, directness and strength only. Reliability and completeness
come from the evidence itself, so the model cannot inflate them.
"""

from enum import StrEnum

from pydantic import BaseModel, computed_field

from incident_investigator.domain.ledger import GateError
from incident_investigator.domain.taxonomy import FAMILY_OF, FaultCategory, Family


class HypothesisStatus(StrEnum):
    ACTIVE = "active"
    REFUTED = "refuted"
    MERGED = "merged"


class Relation(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"


class Directness(StrEnum):
    DIRECT = "direct"
    CORRELATED = "correlated"
    TEMPORAL = "temporal"


class Strength(StrEnum):
    STRONG = "strong"
    MODERATE = "moderate"
    WEAK = "weak"


class Hypothesis(BaseModel):
    id: str
    statement: str
    service: str
    category: FaultCategory
    proposed_by: str
    round: int
    status: HypothesisStatus = HypothesisStatus.ACTIVE
    merged_into: str | None = None

    @computed_field
    @property
    def family(self) -> Family:
        return FAMILY_OF[self.category]


class EvidenceLabel(BaseModel):
    evidence_id: str
    hypothesis_id: str
    relation: Relation
    directness: Directness
    strength: Strength
    rationale: str
    labelled_by: str
    round: int


class HypothesisBoard:
    """Hypotheses plus their labels. A later label for the same pair replaces the earlier one."""

    def __init__(self) -> None:
        self.hypotheses: dict[str, Hypothesis] = {}
        self.labels: dict[tuple[str, str], EvidenceLabel] = {}

    def next_id(self) -> str:
        return f"H{len(self.hypotheses) + 1}"

    def propose(self, statement: str, service: str, category: FaultCategory, *, by: str, round: int,
                known_services: set[str] | None = None) -> Hypothesis:
        statement = statement.strip()
        if known_services and service not in known_services:
            raise GateError(f"Unknown service {service!r}. Use a service from the topology: "
                            f"{', '.join(sorted(known_services))}.")
        if len(statement) < 8:
            raise GateError("The hypothesis statement is empty or too short.")
        for h in self.hypotheses.values():
            if h.statement.casefold() == statement.casefold():
                raise GateError(f"{h.id} already states this; label evidence against it instead.")
        h = Hypothesis(id=self.next_id(), statement=statement, service=service, category=category,
                       proposed_by=by, round=round)
        self.hypotheses[h.id] = h
        return h

    def set_status(self, hypothesis_id: str, status: HypothesisStatus, merged_into: str | None = None) -> Hypothesis:
        h = self._get(hypothesis_id)
        if status == HypothesisStatus.MERGED and merged_into not in self.hypotheses:
            raise GateError("merged needs merged_into set to an existing hypothesis id.")
        h.status, h.merged_into = status, merged_into
        return h

    def label(self, label: EvidenceLabel, known_evidence: set[str]) -> EvidenceLabel:
        if label.evidence_id not in known_evidence:
            raise GateError(f"UnknownEvidence: {label.evidence_id} was not returned by any tool in this run.")
        self._get(label.hypothesis_id)
        self.labels[(label.evidence_id, label.hypothesis_id)] = label
        return label

    def scored(self) -> list[Hypothesis]:
        return [h for h in self.hypotheses.values() if h.status != HypothesisStatus.MERGED]

    def _get(self, hypothesis_id: str) -> Hypothesis:
        h = self.hypotheses.get(hypothesis_id)
        if h is None:
            raise GateError(f"Unknown hypothesis {hypothesis_id}. Known: {', '.join(self.hypotheses) or 'none'}.")
        return h
