"""Reads the shared state for decisions and for agents: scores, termination checks, and a text view."""

from typing import Any

from incident_investigator.domain.confidence import (
    ScoreBoard,
    TerminationCheck,
    score,
    termination_check,
    untested_competitors,
)
from incident_investigator.domain.graph import InvestigationState


def board(state: InvestigationState) -> ScoreBoard:
    return score(state.board.scored(), list(state.board.labels.values()), state.ledger.evidence)


def check(state: InvestigationState) -> TerminationCheck:
    b = board(state)
    untested = untested_competitors(state.board.scored(), list(state.board.labels.values()), b)
    return termination_check(b, open_blocking=len(state.ledger.open_blocking_contradictions()),
                             untested=untested, critic_approved=state.critic_approved)


def scores_payload(state: InvestigationState) -> dict[str, Any]:
    b = board(state)
    hyps = state.board.hypotheses
    return {
        "rows": [{"id": r.hypothesis_id, "statement": hyps[r.hypothesis_id].statement,
                  "service": hyps[r.hypothesis_id].service, "category": str(hyps[r.hypothesis_id].category),
                  "status": str(hyps[r.hypothesis_id].status), "prior": r.prior, "score": round(r.score, 4),
                  "p": round(r.probability, 4), "supporting": r.supporting, "contradicting": r.contradicting}
                 for r in b.rows],
        "unexplained": round(b.unexplained, 4),
        "margin": round(b.margin, 4),
        "labels": [l.model_dump(mode="json") for l in state.board.labels.values()],
        "untested": untested_competitors(state.board.scored(), list(state.board.labels.values()), b),
    }


def describe_state(state: InvestigationState, *, evidence: bool = True) -> str:
    """A compact, deterministic text view of the investigation for agents to read."""
    inc, lg = state.incident, state.ledger
    out = [f"INCIDENT {inc.id} [{inc.severity}] {inc.title}",
           f"impact started {inc.impact_started_at.isoformat()}, declared {inc.declared_at.isoformat()}",
           f"round {state.round} of {state.caps.rounds}, phase {state.phase}"]
    if evidence and lg.evidence:
        out.append("\nEVIDENCE (id, source, completeness: summary; read_evidence gives the full text)")
        for ev in sorted(lg.evidence.values(), key=lambda e: e.id):
            out.append(f"  {ev.id} {ev.source} {ev.completeness}: {_excerpt(ev.summary)}")
    if lg.facts:
        out.append("\nFACTS")
        out += [f"  {f.id}: {f.claim} [{', '.join(f.evidence_ids)}]" for f in lg.facts.values()]
    if lg.inferences:
        out.append("\nINFERENCES")
        out += [f"  {i.id}: {i.claim} (from {', '.join(i.fact_ids)})" for i in lg.inferences.values()]
    if lg.assumptions:
        out.append("\nASSUMPTIONS")
        out += [f"  {a.id}: {a.claim} (verify: {a.how_to_verify})" for a in lg.assumptions.values()]
    if lg.contradictions:
        out.append("\nCONTRADICTIONS")
        for c in lg.contradictions.values():
            res = f" -> {c.resolution}" if c.resolution else ""
            out.append(f"  {c.id} [{c.status}] {c.description} [{', '.join(c.evidence_ids)}]{res}")
    if lg.questions:
        out.append("\nOPEN QUESTIONS")
        out += [f"  {q.id}: {q.question}" for q in lg.questions.values()]
    if state.board.hypotheses:
        b = board(state)
        out.append(f"\nHYPOTHESES (computed P; unexplained={b.unexplained:.2f}, margin={b.margin:.2f})")
        for r in b.rows:
            h = state.board.hypotheses[r.hypothesis_id]
            out.append(f"  {h.id} P={r.probability:.2f} [{h.status}] {h.category} on {h.service}: {h.statement}")
            if r.supporting:
                out.append(f"     for: {', '.join(e for e, _ in r.supporting)}")
            if r.contradicting:
                out.append(f"     against: {', '.join(e for e, _ in r.contradicting)}")
        untested = scores_payload(state)["untested"]
        if untested:
            out.append(f"  untested competitors (no direct evidence, P>=0.05): {', '.join(untested)}")
    if state.failures:
        out.append("\nFAILURES")
        out += [f"  {f.get('what')}: {f.get('error')}" for f in state.failures]
    return "\n".join(out)


def _excerpt(summary: str, lines: int = 4, chars: int = 420) -> str:
    rows = (summary or "").splitlines()
    text = " / ".join(r.strip() for r in rows[:lines])
    more = len(rows) > lines or len(text) > chars
    return text[:chars] + (" ..." if more else "")


def read_evidence(state: InvestigationState, ids: list[str]) -> str:
    out = []
    for eid in ids:
        ev = state.ledger.evidence.get(eid)
        out.append(f"{eid}: unknown evidence id" if ev is None else
                   f"{eid} ({ev.source}, {ev.connector}, completeness={ev.completeness})\n{ev.summary}")
    return "\n\n".join(out)
