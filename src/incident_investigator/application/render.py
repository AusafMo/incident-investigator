"""Renders a report as markdown (for the run folder) and as a Slack message."""

from incident_investigator.domain.report import Report
from incident_investigator.domain.taxonomy import Verdict


def to_markdown(r: Report) -> str:
    out = [f"# {r.incident_id}: {r.verdict.upper()}", "", r.summary, ""]
    if r.root_cause:
        out += [f"**Root cause:** `{r.root_cause.category}` on `{r.root_cause.service}`", ""]
        out += [f"{i}. {step}" for i, step in enumerate(r.root_cause.causal_chain, 1)] + [""]
    out += ["## Hypotheses", "", "| id | P | status | hypothesis | for | against |", "|---|---|---|---|---|---|"]
    out += [f"| {h.id} | {h.probability:.2f} | {h.status} | {h.statement} ({h.category} on {h.service}) | "
            f"{', '.join(h.supporting) or '-'} | {', '.join(h.contradicting) or '-'} |" for h in r.hypotheses]
    out += [f"| - | {r.unexplained_probability:.2f} | - | unexplained (none of the above) | | |", ""]
    if r.facts:
        out += ["## Facts (each cites evidence)", ""] + [f"- {f.claim} `{', '.join(f.evidence_ids)}`" for f in r.facts] + [""]
    if r.inferences:
        out += ["## Inferences", ""] + [f"- {i}" for i in r.inferences] + [""]
    if r.assumptions:
        out += ["## Assumptions (not verified)", ""] + [f"- {a.claim} (verify: {a.how_to_verify})" for a in r.assumptions] + [""]
    if r.contradictions:
        out += ["## Contradictions", ""] + [f"- [{c.status}] {c.description}" + (f": {c.resolution}" if c.resolution else "")
                                            for c in r.contradictions] + [""]
    if r.actions:
        out += ["## Recommended actions", ""] + [f"- **{a.action}** {a.rationale}" + (f" ({', '.join(a.fact_ids)})" if a.fact_ids else "")
                                                for a in r.actions] + [""]
    for title, items in (("Ruled out", r.ruled_out), ("Not checked", r.not_checked),
                         ("Missing evidence", r.missing_evidence), ("Open questions", r.open_questions)):
        if items:
            out += [f"## {title}", ""] + [f"- {x}" for x in items] + [""]
    out += [f"_Terminated: {r.termination_reason}. Checks: "
            + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in r.termination_checks.items()) + "_"]
    return "\n".join(out)


def to_slack(r: Report) -> str:
    head = {Verdict.CONCLUSIVE: "Root cause found", Verdict.INCONCLUSIVE: "Inconclusive",
            Verdict.NO_INCIDENT: "No incident"}[r.verdict]
    lines = [f"*{r.incident_id}: {head}*", r.summary]
    if r.root_cause:
        top = r.hypotheses[0]
        lines.append(f"Root cause: `{r.root_cause.category}` on `{r.root_cause.service}` (P {top.probability:.2f})")
    elif r.hypotheses:
        top = r.hypotheses[0]
        lines.append(f"Leading: {top.statement} (P {top.probability:.2f}, unexplained {r.unexplained_probability:.2f})")
    if r.ruled_out:
        lines.append("Ruled out: " + "; ".join(r.ruled_out[:4]))
    if r.actions:
        lines.append("Actions:\n" + "\n".join(f"• {a.action}" for a in r.actions[:5]))
    if r.missing_evidence:
        lines.append("To decide: " + "; ".join(r.missing_evidence[:4]))
    lines.append("_Written by the investigation agents; facts cite evidence ids in the full report._")
    return "\n".join(lines)
