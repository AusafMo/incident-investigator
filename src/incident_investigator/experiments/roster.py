"""The multi-agent team's roles. The critic is the core verifier role, shared unchanged."""

from incident_investigator.application.agents.roster import (
    CHANGE_DATA,
    CORE_SUBMIT_TOOL,
    CRITIC,
    OBSERVABILITY_DATA,
    Role,
    instructions,
    prompt,
    render,
)

__all__ = ["CHANGE_DATA", "FINDINGS_TOOLS", "OBSERVABILITY_DATA", "ROLES", "SUBMIT_TOOL", "Role", "instructions",
           "prompt", "render"]

FINDINGS_TOOLS = frozenset({"view_state", "read_evidence", "record_fact", "record_assumption", "flag_contradiction",
                            "add_open_question", "submit_findings"})

ROLES: dict[str, Role] = {r.name: r for r in (
    Role("orchestrator", "Plans each round and writes the requests specialists work on.",
         frozenset({"knowledge/context"}), frozenset({"view_state", "submit_plan"}), 8),
    Role("observability", "Investigates logs, metrics and traces against baselines.",
         OBSERVABILITY_DATA, FINDINGS_TOOLS, 24),
    Role("change", "Examines deployments, config changes, feature flags and service dependencies.",
         CHANGE_DATA, FINDINGS_TOOLS, 24),
    Role("reconciler", "Works out why seemingly irreconcilable evidence disagrees.",
         OBSERVABILITY_DATA | CHANGE_DATA,
         frozenset({"view_state", "read_evidence", "record_fact", "flag_contradiction", "resolve_contradiction",
                    "add_open_question",
                    "submit_findings"}), 20),
    Role("reasoning", "Develops and compares competing root-cause hypotheses.",
         frozenset(), frozenset({"view_state", "read_evidence", "propose_hypothesis", "label_evidence", "set_hypothesis_status",
                                 "record_inference", "record_assumption", "flag_contradiction", "submit_ranking"}), 30),
    CRITIC,
    Role("reporter", "Writes the final report and remediation recommendations.",
         frozenset(), frozenset({"view_state", "read_evidence", "record_fact", "record_inference", "record_assumption",
                                 "submit_report"}), 24),
)}

SUBMIT_TOOL = {"orchestrator": "submit_plan", "observability": "submit_findings", "change": "submit_findings",
               "reconciler": "submit_findings", "reasoning": "submit_ranking", **CORE_SUBMIT_TOOL,
               "reporter": "submit_report"}
