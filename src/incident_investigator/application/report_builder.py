"""Assembles the final report from the shared state, the reporter's narrative and the termination result.

The verdict is enforced here, not taken on trust: "conclusive" stands only if the computed checks
pass. The root cause is the leading hypothesis, so the narrative cannot name a different one.
"""

from typing import Any

from incident_investigator.application import assessment
from incident_investigator.domain.graph import InvestigationState
from incident_investigator.domain.hypotheses import HypothesisStatus
from incident_investigator.domain.report import (
    Action,
    RankedHypothesis,
    Report,
    ReportAssumption,
    ReportContradiction,
    ReportFact,
    Lesson,
    RootCause,
)
from incident_investigator.domain.taxonomy import Verdict


def build_report(state: InvestigationState, *, system: str, narrative: dict[str, Any] | None,
                 termination_reason: str) -> Report:
    narrative = narrative or {}
    board = assessment.board(state)
    check = assessment.check(state)
    hyps = state.board.hypotheses
    lg = state.ledger

    claimed = narrative.get("verdict")
    if check.conclusive:
        verdict = Verdict.CONCLUSIVE
    elif claimed == Verdict.NO_INCIDENT:
        verdict = Verdict.NO_INCIDENT
    else:
        verdict = Verdict.INCONCLUSIVE

    root_cause = None
    top = board.top
    if verdict == Verdict.CONCLUSIVE and top is not None:
        h = hyps[top.hypothesis_id]
        chain = narrative.get("causal_chain") or [h.statement]
        root_cause = RootCause(service=h.service, category=h.category, causal_chain=chain)

    ranked = [RankedHypothesis(id=r.hypothesis_id, statement=hyps[r.hypothesis_id].statement,
                               service=hyps[r.hypothesis_id].service, category=hyps[r.hypothesis_id].category,
                               probability=round(r.probability, 4), status=str(hyps[r.hypothesis_id].status),
                               supporting=[e for e, _ in r.supporting], contradicting=[e for e, _ in r.contradicting])
              for r in board.rows]

    ruled_out = list(narrative.get("ruled_out") or [])
    for h in hyps.values():
        if h.status == HypothesisStatus.REFUTED and not any(h.id in line for line in ruled_out):
            ruled_out.append(f"{h.id}: {h.statement} (refuted by direct evidence)")

    missing = list(narrative.get("missing_evidence") or [])
    if verdict == Verdict.INCONCLUSIVE and not missing:
        missing = [f"Evidence to resolve: {c.description}" for c in lg.open_blocking_contradictions()] or \
                  ["Direct evidence for or against the leading hypotheses."]

    not_checked = list(narrative.get("not_checked") or [])
    not_checked += [f"{f['what']}: {f['error']}" for f in state.failures if f"{f['what']}" not in " ".join(not_checked)]

    summary = narrative.get("summary") or _fallback_summary(state, verdict, board)
    return Report(
        incident_id=state.incident.id, system=system, verdict=verdict, summary=summary, root_cause=root_cause,
        hypotheses=ranked, unexplained_probability=round(board.unexplained, 4),
        facts=[ReportFact(id=f.id, claim=f.claim, evidence_ids=f.evidence_ids) for f in lg.facts.values()],
        inferences=[i.claim for i in lg.inferences.values()],
        assumptions=[ReportAssumption(claim=a.claim, how_to_verify=a.how_to_verify) for a in lg.assumptions.values()],
        contradictions=[ReportContradiction(description=c.description, evidence_ids=c.evidence_ids,
                                            status=str(c.status), resolution=c.resolution)
                        for c in lg.contradictions.values()],
        ruled_out=ruled_out, not_checked=not_checked,
        open_questions=[q.question for q in lg.questions.values()],
        actions=[Action(**a) for a in narrative.get("actions") or []],
        missing_evidence=missing if verdict != Verdict.CONCLUSIVE else [],
        lessons=[Lesson(**l) for l in narrative.get("lessons") or []],
        termination_reason=termination_reason, termination_checks=check.checks,
    )


def _fallback_summary(state: InvestigationState, verdict: Verdict, board) -> str:
    top = board.top
    if top is None:
        return f"{state.incident.id}: no hypotheses were formed; the investigation is {verdict}."
    h = state.board.hypotheses[top.hypothesis_id]
    return (f"{state.incident.id}: {verdict}. Leading hypothesis {h.id} ({h.category} on {h.service}) at "
            f"P={top.probability:.2f}: {h.statement}")
