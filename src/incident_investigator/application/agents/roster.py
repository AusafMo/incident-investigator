"""Agent roles: what each may query, which state tools it may use, and its instructions.

The core systems build one role agent of their own, the verifier (critic). The single investigator's role is in
baseline.py; the experimental multi-agent team's roles are in incident_investigator.experiments.roster. Every
role's prompt is in application/prompts.
"""

import re
from dataclasses import dataclass
from importlib.resources import files

OBSERVABILITY_DATA = frozenset({"observability/metrics", "observability/logs", "observability/traces",
                                "knowledge/context", "external/web"})
CHANGE_DATA = frozenset({"change/deploys", "change/config", "change/flags", "knowledge/context",
                         "knowledge/incidents", "work/issues", "infrastructure/kubernetes"})


@dataclass(frozen=True)
class Role:
    name: str
    description: str
    data: frozenset[str]
    state: frozenset[str]
    # MAF's per-request cap on tool calls (agent-level budget).
    max_function_calls: int


CRITIC = Role("critic", "Verifies the leading theory and decides whether the investigation may stop.",
              frozenset(), frozenset({"view_state", "read_evidence", "add_open_question", "submit_verdict"}), 12)

# The roles the core systems build, and the tool each must end its task with.
CORE_ROLES: dict[str, Role] = {CRITIC.name: CRITIC}
CORE_SUBMIT_TOOL = {"critic": "submit_verdict"}


_CONDITIONAL = re.compile(r"\{\{if ([a-z_,]+)\}\}(.*?)\{\{end\}\}", re.DOTALL)


def render(text: str, unavailable: frozenset[str] = frozenset()) -> str:
    """Resolve `{{if tool[,tool]}}...{{end}}` blocks: keep the text only if every named tool is available. With
    every tool available the result is the prompt as written, so prompts (and recorded runs) are unchanged."""
    return _CONDITIONAL.sub(lambda m: "" if set(m.group(1).split(",")) & unavailable else m.group(2), text)


def prompt(name: str, unavailable: frozenset[str] = frozenset()) -> str:
    return render((files("incident_investigator.application.prompts") / f"{name}.md").read_text(), unavailable)


def instructions(role: str, unavailable: frozenset[str] = frozenset()) -> str:
    return prompt("_common", unavailable) + "\n" + prompt(role, unavailable)
