"""The agent roles: what each may query, which state tools it may use, and its instructions."""

import re
from dataclasses import dataclass
from importlib.resources import files

OBSERVABILITY_DATA = frozenset({"observability/metrics", "observability/logs", "observability/traces",
                                "knowledge/context", "external/web"})
CHANGE_DATA = frozenset({"change/deploys", "change/config", "change/flags", "knowledge/context",
                         "knowledge/incidents", "work/issues", "infrastructure/kubernetes"})
FINDINGS_TOOLS = frozenset({"view_state", "read_evidence", "record_fact", "record_assumption", "flag_contradiction",
                            "add_open_question", "submit_findings"})


@dataclass(frozen=True)
class Role:
    name: str
    description: str
    data: frozenset[str]
    state: frozenset[str]
    # MAF's per-request cap on tool calls (agent-level budget).
    max_function_calls: int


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
    Role("critic", "Verifies the leading theory and decides whether the investigation may stop.",
         frozenset(), frozenset({"view_state", "read_evidence", "add_open_question", "submit_verdict"}), 12),
    Role("reporter", "Writes the final report and remediation recommendations.",
         frozenset(), frozenset({"view_state", "read_evidence", "record_fact", "record_inference", "record_assumption",
                                 "submit_report"}), 24),
)}


_CONDITIONAL = re.compile(r"\{\{if ([a-z_,]+)\}\}(.*?)\{\{end\}\}", re.DOTALL)


def render(text: str, unavailable: frozenset[str] = frozenset()) -> str:
    """Resolve `{{if tool[,tool]}}...{{end}}` blocks: keep the text only if every named tool is available. With
    every tool available the result is the prompt as written, so prompts (and recorded runs) are unchanged."""
    return _CONDITIONAL.sub(lambda m: "" if set(m.group(1).split(",")) & unavailable else m.group(2), text)


def prompt(name: str, unavailable: frozenset[str] = frozenset()) -> str:
    return render((files("incident_investigator.application.prompts") / f"{name}.md").read_text(), unavailable)


def instructions(role: str, unavailable: frozenset[str] = frozenset()) -> str:
    return prompt("_common", unavailable) + "\n" + prompt(role, unavailable)


SUBMIT_TOOL = {"orchestrator": "submit_plan", "observability": "submit_findings", "change": "submit_findings",
               "reconciler": "submit_findings", "reasoning": "submit_ranking", "critic": "submit_verdict",
               "reporter": "submit_report"}

# The roles the core systems build: the verifier only.
CORE_ROLES: dict[str, Role] = {"critic": ROLES["critic"]}
CORE_SUBMIT_TOOL = {"critic": SUBMIT_TOOL["critic"]}
