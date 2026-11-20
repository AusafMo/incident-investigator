"""Small builders shared by domain tests."""

from datetime import UTC, datetime

from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind
from incident_investigator.domain.hypotheses import Directness, EvidenceLabel, Hypothesis, Relation, Strength
from incident_investigator.domain.incident import Incident, Severity
from incident_investigator.domain.taxonomy import FaultCategory

KIND_BY_PREFIX = {
    "met": SourceKind.METRICS, "log": SourceKind.LOGS, "trc": SourceKind.TRACES, "dep": SourceKind.DEPLOYS,
    "cfg": SourceKind.CONFIG, "flg": SourceKind.FLAGS, "tkt": SourceKind.TICKETS, "inc": SourceKind.HISTORY,
    "web": SourceKind.WEB, "ctx": SourceKind.CONTEXT, "alert": SourceKind.ALERT,
}


def evidence(eid: str, completeness: Completeness = Completeness.COMPLETE) -> Evidence:
    kind = KIND_BY_PREFIX[eid.split(":")[1].split("-")[0]]
    return Evidence(id=eid, kind=kind, source=str(kind), connector="test", query={}, summary=eid,
                    completeness=completeness)


def hyp(hid: str, category: FaultCategory, service: str = "svc") -> Hypothesis:
    return Hypothesis(id=hid, statement=f"{hid} statement", service=service, category=category,
                      proposed_by="reasoning", round=1)


def label(eid: str, hid: str, sign: int, directness: str, strength: str) -> EvidenceLabel:
    return EvidenceLabel(evidence_id=eid, hypothesis_id=hid,
                         relation=Relation.SUPPORTS if sign > 0 else Relation.CONTRADICTS,
                         directness=Directness(directness), strength=Strength(strength),
                         rationale="test", labelled_by="reasoning", round=1)


def incident(error_signature: str | None = None) -> Incident:
    now = datetime(2026, 11, 20, 10, 5, tzinfo=UTC)
    return Incident(id="INC-T", title="Checkout failures", description="EU checkout failing",
                    severity=Severity.SEV2, declared_at=now, impact_started_at=now, error_signature=error_signature)
