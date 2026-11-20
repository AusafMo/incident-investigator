"""The final report. Structured first, so the grader can score it and renderers can format it."""

from pydantic import BaseModel, Field

from incident_investigator.domain.taxonomy import FaultCategory, Verdict


class RootCause(BaseModel):
    service: str
    category: FaultCategory
    causal_chain: list[str] = Field(min_length=1)


class RankedHypothesis(BaseModel):
    id: str
    statement: str
    service: str
    category: FaultCategory
    probability: float
    status: str
    supporting: list[str] = Field(default_factory=list)
    contradicting: list[str] = Field(default_factory=list)


class ReportFact(BaseModel):
    id: str
    claim: str
    evidence_ids: list[str]


class ReportAssumption(BaseModel):
    claim: str
    how_to_verify: str


class ReportContradiction(BaseModel):
    description: str
    evidence_ids: list[str]
    status: str
    resolution: str | None = None


class Action(BaseModel):
    action: str
    rationale: str
    fact_ids: list[str] = Field(default_factory=list)


class Lesson(BaseModel):
    service: str
    lesson: str


class Report(BaseModel):
    incident_id: str
    system: str
    verdict: Verdict
    summary: str
    root_cause: RootCause | None = None
    hypotheses: list[RankedHypothesis]
    unexplained_probability: float
    facts: list[ReportFact]
    inferences: list[str] = Field(default_factory=list)
    assumptions: list[ReportAssumption] = Field(default_factory=list)
    contradictions: list[ReportContradiction] = Field(default_factory=list)
    ruled_out: list[str] = Field(default_factory=list)
    not_checked: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    lessons: list[Lesson] = Field(default_factory=list)
    termination_reason: str
    termination_checks: dict[str, bool] = Field(default_factory=dict)
