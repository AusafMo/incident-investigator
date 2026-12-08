"""Unconfigured sources disappear: no tool, no prompt mention, no "missing evidence" citation."""

import itertools
import re

import pytest

from incident_investigator.application.agents.roster import ROLES, instructions, prompt, render
from incident_investigator.application.baseline import _instructions
from incident_investigator.application.tools import DATA_TOOLS, check_missing, data_tools
from incident_investigator.domain.ledger import GateError
from incident_investigator.infrastructure.connectors.registry import CATEGORY_TOOLS
from tests.application.harness import make_ctx

# Categories a real deployment may leave unconfigured (context and incident history always come from the
# knowledge base).
OPTIONAL = {"observability/metrics": "metrics", "observability/logs": "logs", "observability/traces": "traces",
            "change/deploys": "deploys", "change/config": "diffs", "change/flags": "flags", "work/issues": "tickets",
            "infrastructure/kubernetes": "kubernetes", "external/web": "web"}
ALL_DATA = set().union(*(r.data for r in ROLES.values()))


def test_every_data_tool_belongs_to_one_category():
    listed = [t for tools in CATEGORY_TOOLS.values() for t in tools]
    assert sorted(listed) == sorted(DATA_TOOLS)


def test_prompts_are_unchanged_when_every_source_is_configured():
    for name in ("_common", "change", "observability", "orchestrator", "single_agent"):
        text = prompt(name)
        assert "{{" not in text and "}}" not in text
    assert instructions("change") == prompt("_common") + "\n" + prompt("change")


@pytest.mark.parametrize("off", [frozenset(c) for n in (1, 2) for c in itertools.combinations(OPTIONAL, n)]
                         + [frozenset(OPTIONAL)])
def test_prompts_never_mention_a_missing_tool(off):
    missing = frozenset(t for cat in off for t in CATEGORY_TOOLS[cat])
    texts = [instructions(role, missing) for role in ROLES] + [_instructions("self_verify", unavailable=missing)]
    for text in texts:
        assert "{{" not in text
        for tool in missing:
            assert not re.search(rf"\b{tool}\b", text), (sorted(off), tool)


def test_render_keeps_text_only_when_all_named_tools_exist():
    text = "a{{if x}} X{{end}}{{if x,y}} XY{{end}} b"
    assert render(text) == "a X XY b"
    assert render(text, frozenset({"y"})) == "a X b"
    assert render(text, frozenset({"x"})) == "a b"


async def test_missing_sources_lose_their_tools_and_cannot_be_cited(tmp_path):
    ctx = await make_ctx(tmp_path)
    try:
        assert ctx.data.missing_tools() == frozenset()
        ctx.data.flags = ctx.data.traces = ctx.data.kubernetes = None
        missing = ctx.data.missing_tools()
        assert missing == {"flag_history", "search_traces", "describe_object", "object_changes"}
        names = {t.__name__ for t in data_tools(ctx, "change", ALL_DATA)}
        assert not names & missing and {"list_deployments", "query_metric"} <= names
        ctx.tool_outcomes.append(("flag_history", "ERROR"))
        with pytest.raises(GateError, match="Unknown source"):
            check_missing(ctx, ["flag_history: flag changes in the window"])
        ctx.tool_outcomes.append(("query_logs", "NO_DATA"))
        check_missing(ctx, ["query_logs: payments-api logs in the window"])
    finally:
        await ctx.data.aclose()
