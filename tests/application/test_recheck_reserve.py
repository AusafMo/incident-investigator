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


async def test_budget_hint_reaches_the_model_when_the_result_is_a_content_list(tmp_path):
    """MAF passes function middleware a list of contents, not a string; the hint must still be appended."""
    ctx = await make_ctx(tmp_path, caps=BudgetCaps(tool_calls=CAP))
    ctx.system = "single-verified"
    guard = ToolGuard(ctx, "investigator")

    async def call_next() -> None:
        ctx.state.usage.tool_calls += 1
        context.result = [SimpleNamespace(text="cpu 91%")]

    context = SimpleNamespace(function=SimpleNamespace(name="query_metric"), result=None)
    await guard.process(context, call_next)
    assert context.result == f"cpu 91%\n({CAP - 1 - RECHECK_QUERIES} data queries left in this run.)"


async def test_parallel_calls_near_the_cap_cannot_spend_the_reserve(tmp_path):
    """Calls in one turn run concurrently; each is admitted against the queries already in flight, not only the
    finished ones, so a burst at the edge of the budget stops at the reserve."""
    import asyncio

    ctx = await make_ctx(tmp_path, caps=BudgetCaps(tool_calls=CAP))
    ctx.system = "single-verified"
    guard = ToolGuard(ctx, "investigator")
    ctx.state.usage.tool_calls = CAP - RECHECK_QUERIES - 2  # two usable queries left
    gate = asyncio.Event()

    async def one() -> tuple[bool, str]:
        ran = False

        async def call_next() -> None:
            nonlocal ran
            ran = True
            await gate.wait()  # all calls are admitted (or refused) before any finishes
            ctx.state.usage.tool_calls += 1
            context.result = "data"

        context = SimpleNamespace(function=SimpleNamespace(name="query_metric"), result=None)
        await guard.process(context, call_next)
        return ran, context.result

    tasks = [asyncio.create_task(one()) for _ in range(5)]
    await asyncio.sleep(0)
    gate.set()
    results = await asyncio.gather(*tasks)
    assert sum(ran for ran, _ in results) == 2
    assert ctx.state.usage.tool_calls == CAP - RECHECK_QUERIES
    assert ctx.queries_in_flight == 0
    assert [r for _, r in results if r.startswith("data")] == [f"data\n({n} data queries left in this run.)" for n in (1, 0)]
