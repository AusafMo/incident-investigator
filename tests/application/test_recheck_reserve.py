"""The investigating agents leave the critic's re-check queries unspent (D-51)."""

from types import SimpleNamespace

import pytest

from incident_investigator.application.middleware import ToolGuard
from incident_investigator.application.recheck import RECHECK_QUERIES
from incident_investigator.domain.budget import BudgetCaps
from tests.application.harness import make_ctx

CAP = 10


async def _call(guard: ToolGuard) -> tuple[bool, str]:
    ran = False

    async def call_next() -> None:
        nonlocal ran
        ran = True
        guard.ctx.state.usage.tool_calls += 1
        context.result = "data"

    context = SimpleNamespace(function=SimpleNamespace(name="query_metric"), result=None)
    await guard.process(context, call_next)
    return ran, context.result


@pytest.mark.parametrize(("system", "agent", "usable"), [
    ("single-verified", "investigator", CAP - RECHECK_QUERIES),
    ("multi-agent", "observability", CAP - RECHECK_QUERIES),
    ("single-agent", "investigator", CAP),  # no critic, nothing to reserve
    ("single-verified", "critic", CAP),  # the re-check's own agent may use the reserve
])
async def test_reserve(tmp_path, system, agent, usable):
    ctx = await make_ctx(tmp_path, caps=BudgetCaps(tool_calls=CAP))
    ctx.system = system
    guard = ToolGuard(ctx, agent)
    results = [await _call(guard) for _ in range(CAP + 1)]
    assert sum(ran for ran, _ in results) == usable
    if usable < CAP:
        assert "reserved for the critic's re-check" in results[usable][1]
