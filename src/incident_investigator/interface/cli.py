"""Command-line entry point."""

import argparse
import asyncio
import logging
from pathlib import Path

from incident_investigator import __version__
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps

SCENARIOS = Path("data/scenarios")


def scenario_path(name: str) -> Path:
    path = Path(name)
    if path.exists():
        return path
    candidate = SCENARIOS / name
    if candidate.exists():
        return candidate
    raise SystemExit(f"Scenario not found: {name}. Available: {', '.join(sorted(p.name for p in SCENARIOS.iterdir()))}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="investigator", description="Multi-agent incident investigation.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    inv = sub.add_parser("investigate", help="Investigate one scenario and write a report under runs/.")
    inv.add_argument("scenario", help="Scenario name under data/scenarios, or a path")
    inv.add_argument("--system", choices=["multi-agent", "single-agent"], default="multi-agent")
    inv.add_argument("--mode", choices=["live", "record", "replay"], help="Override LLM_MODE")
    inv.add_argument("--rounds", type=int, default=3, help="Round cap (multi-agent)")
    inv.add_argument("--tool-calls", type=int, default=40, help="Tool-call cap")
    return parser


def _settings(args) -> Settings:
    overrides = {"llm_mode": args.mode} if getattr(args, "mode", None) else {}
    return Settings(**overrides)


async def _investigate(args) -> None:
    from incident_investigator.application.service import investigate

    settings = _settings(args)
    caps = BudgetCaps(rounds=args.rounds, tool_calls=args.tool_calls)
    runner = {}
    if args.system == "single-agent":
        from incident_investigator.application.baseline import run_single_agent
        runner = {"runner": run_single_agent}
    result = await investigate(scenario_path(args.scenario), settings, system=args.system, caps=caps, **runner)
    r, usage = result.report, result.ctx.state.usage
    print(f"{r.incident_id}: {r.verdict.upper()}  ({result.run_dir})")
    if r.root_cause:
        print(f"root cause: {r.root_cause.category} on {r.root_cause.service}")
    for h in r.hypotheses[:4]:
        print(f"  {h.id} P={h.probability:.2f} {h.category} on {h.service}: {h.statement}")
    print(f"rounds={usage.rounds} tool_calls={usage.tool_calls} tokens={usage.tokens} wall={usage.wall_seconds:.0f}s")


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("agent_framework").setLevel(logging.CRITICAL)
    if args.command == "investigate":
        asyncio.run(_investigate(args))
    else:
        parser.print_help()
