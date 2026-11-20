"""The investigation ledger and its gate.

State tools are the only writers. Every write is validated here: a fact must cite evidence a tool
actually returned in this run, an inference must cite recorded facts, an assumption must say how to
verify it. Entry ids are derived from content so parallel writers and replays agree on them.
"""

import hashlib
from collections.abc import Iterable
from enum import StrEnum

from pydantic import BaseModel, Field

from incident_investigator.domain.evidence import Completeness, Evidence


class GateError(ValueError):
    """A ledger write was refused. The message is written for the model that made the call."""


class ResolutionStatus(StrEnum):
    OPEN = "open"
    EXPLAINED = "explained"
    ONE_SIDE_WINS = "one_side_wins"
    BOTH_TRUE_SCOPED = "both_true_scoped"
    UNRESOLVED = "unresolved"


def _entry_id(prefix: str, *parts: object) -> str:
    blob = "|".join(str(p) for p in parts)
    return f"{prefix}-{hashlib.sha256(blob.encode()).hexdigest()[:6]}"


class _Entry(BaseModel):
    id: str
    recorded_by: str
    round: int


class Fact(_Entry):
    claim: str
    evidence_ids: list[str]


class Inference(_Entry):
    claim: str
    fact_ids: list[str]


class Assumption(_Entry):
    claim: str
    how_to_verify: str


class Contradiction(_Entry):
    description: str
    evidence_ids: list[str]
    blocking_for: list[str] = Field(default_factory=list)
    status: ResolutionStatus = ResolutionStatus.OPEN
    resolution: str | None = None
    resolution_evidence: list[str] = Field(default_factory=list)
    winner: str | None = None
    resolved_by: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status in (ResolutionStatus.OPEN, ResolutionStatus.UNRESOLVED)


class OpenQuestion(_Entry):
    question: str
    evidence_ids: list[str] = Field(default_factory=list)
    blocking: bool = False


_MIN_TEXT = 8


def _require_text(value: str, what: str) -> str:
    value = (value or "").strip()
    if len(value) < _MIN_TEXT:
        raise GateError(f"{what} is empty or too short; write it as a full sentence.")
    return value


class Ledger:
    def __init__(self) -> None:
        self.evidence: dict[str, Evidence] = {}
        self.facts: dict[str, Fact] = {}
        self.inferences: dict[str, Inference] = {}
        self.assumptions: dict[str, Assumption] = {}
        self.contradictions: dict[str, Contradiction] = {}
        self.questions: dict[str, OpenQuestion] = {}

    # Evidence is registered by the tool layer, never by an agent.
    def register_evidence(self, evidence: Evidence) -> None:
        self.evidence.setdefault(evidence.id, evidence)

    def _check_evidence(self, ids: Iterable[str], *, usable_only: bool = True) -> list[str]:
        ids = list(dict.fromkeys(i.strip() for i in ids if i and i.strip()))
        if not ids:
            raise GateError("No evidence ids cited. Cite the ids shown in tool results, e.g. ev:met-1a2b3c4d.")
        unknown = [i for i in ids if i not in self.evidence]
        if unknown:
            known = ", ".join(sorted(self.evidence)[:12]) or "none yet"
            raise GateError(
                f"UnknownEvidence: {', '.join(unknown)} was not returned by any tool in this run. "
                f"Cite only ids from tool results. Known ids: {known}."
            )
        if usable_only:
            failed = [i for i in ids if self.evidence[i].completeness == Completeness.FAILED]
            if failed:
                raise GateError(f"{', '.join(failed)} came from a failed call and cannot support a claim.")
        return ids

    def record_fact(self, claim: str, evidence_ids: Iterable[str], *, by: str, round: int) -> Fact:
        claim = _require_text(claim, "The fact")
        ids = self._check_evidence(evidence_ids)
        fact = Fact(id=_entry_id("F", claim, sorted(ids)), claim=claim, evidence_ids=ids, recorded_by=by, round=round)
        return self.facts.setdefault(fact.id, fact)

    def record_inference(self, claim: str, fact_ids: Iterable[str], *, by: str, round: int) -> Inference:
        claim = _require_text(claim, "The inference")
        ids = list(dict.fromkeys(fact_ids))
        if not ids:
            raise GateError("An inference must cite at least one recorded fact id (F-...).")
        unknown = [i for i in ids if i not in self.facts]
        if unknown:
            raise GateError(f"Unknown fact ids: {', '.join(unknown)}. Record the facts first with record_fact.")
        inf = Inference(id=_entry_id("I", claim, sorted(ids)), claim=claim, fact_ids=ids, recorded_by=by, round=round)
        return self.inferences.setdefault(inf.id, inf)

    def record_assumption(self, claim: str, how_to_verify: str, *, by: str, round: int) -> Assumption:
        claim = _require_text(claim, "The assumption")
        how = _require_text(how_to_verify, "how_to_verify")
        a = Assumption(id=_entry_id("A", claim), claim=claim, how_to_verify=how, recorded_by=by, round=round)
        return self.assumptions.setdefault(a.id, a)

    def flag_contradiction(self, description: str, evidence_ids: Iterable[str], *, by: str, round: int,
                           blocking_for: Iterable[str] = ()) -> Contradiction:
        description = _require_text(description, "The contradiction description")
        ids = self._check_evidence(evidence_ids, usable_only=False)
        if len(ids) < 2:
            raise GateError("A contradiction needs at least two evidence ids that disagree.")
        c = Contradiction(id=_entry_id("C", sorted(ids)), description=description, evidence_ids=ids,
                          blocking_for=list(blocking_for), recorded_by=by, round=round)
        return self.contradictions.setdefault(c.id, c)

    def resolve_contradiction(self, contradiction_id: str, status: ResolutionStatus, resolution: str, *,
                              by: str, evidence_ids: Iterable[str] = (), winner: str | None = None) -> Contradiction:
        c = self.contradictions.get(contradiction_id)
        if c is None:
            raise GateError(f"Unknown contradiction {contradiction_id}.")
        if status == ResolutionStatus.OPEN:
            raise GateError("A resolution cannot set the status back to open.")
        resolution = _require_text(resolution, "The resolution")
        extra = self._check_evidence(evidence_ids) if list(evidence_ids) else []
        if status == ResolutionStatus.ONE_SIDE_WINS and winner not in c.evidence_ids:
            raise GateError(f"one_side_wins needs winner set to one of {', '.join(c.evidence_ids)}.")
        c.status, c.resolution, c.resolution_evidence, c.resolved_by = status, resolution, extra, by
        c.winner = winner if status == ResolutionStatus.ONE_SIDE_WINS else None
        return c

    def add_question(self, question: str, *, by: str, round: int, evidence_ids: Iterable[str] = (),
                     blocking: bool = False) -> OpenQuestion:
        question = _require_text(question, "The question")
        ids = self._check_evidence(evidence_ids, usable_only=False) if list(evidence_ids) else []
        q = OpenQuestion(id=_entry_id("Q", question), question=question, evidence_ids=ids, blocking=blocking,
                         recorded_by=by, round=round)
        return self.questions.setdefault(q.id, q)

    def open_blocking_contradictions(self) -> list[Contradiction]:
        return [c for c in self.contradictions.values() if c.is_open and c.blocking_for]

    def cited_evidence(self) -> set[str]:
        cited = {e for f in self.facts.values() for e in f.evidence_ids}
        cited |= {e for c in self.contradictions.values() for e in (*c.evidence_ids, *c.resolution_evidence)}
        return cited
