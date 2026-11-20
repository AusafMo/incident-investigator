"""Command-line entry point."""

import argparse
import asyncio
import logging
from pathlib import Path

from incident_investigator import __version__
from incident_investigator.application.systems import SYSTEMS, runner_for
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
    inv.add_argument("--system", choices=list(SYSTEMS), default="multi-agent")
    inv.add_argument("--mode", choices=["live", "record", "replay"], help="Override LLM_MODE")
    inv.add_argument("--rounds", type=int, default=3, help="Round cap (multi-agent)")
    inv.add_argument("--tool-calls", type=int, default=40, help="Tool-call cap")

    ev = sub.add_parser("eval", help="Run the scored scenarios on both systems and grade them.")
    ev.add_argument("--batch", required=True, help="Batch name; results go to docs/eval/<batch>/")
    ev.add_argument("--scenarios", help="Comma-separated scenario names (default: all sc-*)")
    ev.add_argument("--systems", default="multi-agent,single-agent", help=f"Comma-separated: {', '.join(SYSTEMS)}")
    ev.add_argument("--repeats", type=int, default=1)
    ev.add_argument("--concurrency", type=int, default=4)
    ev.add_argument("--wall-seconds", type=float, default=600.0, help="Per-run wall-time cap")
    ev.add_argument("--tokens", type=int, default=800_000, help="Per-run token cap")
    ev.add_argument("--tool-calls", type=int, default=40, help="Per-run data tool-call cap")
    ev.add_argument("--mode", choices=["live", "record", "replay"], default="record",
                    help="record (default) stores LLM responses so the batch can be replayed offline")

    itb = sub.add_parser("itbench", help="ITBench-Lite sense check (unscored).")
    itb.add_argument("action", choices=["import", "run"])
    itb.add_argument("scenarios", nargs="+", type=int, help="ITBench SRE scenario numbers, e.g. 16 21 80 102")
    itb.add_argument("--concurrency", type=int, default=2)
    itb.add_argument("--tool-calls", type=int, default=40, help="Per-run data tool-call cap")
    itb.add_argument("--systems", default="multi-agent", help=f"Comma-separated: {', '.join(SYSTEMS)}")
    enq = sub.add_parser("enqueue", help="Queue investigations for workers.")
    enq.add_argument("scenarios", nargs="+", help="Scenario names under data/scenarios")
    enq.add_argument("--system", choices=list(SYSTEMS), default="multi-agent")
    enq.add_argument("--queue", default="runs/queue")

    wk = sub.add_parser("worker", help="Process queued investigations; run several for multiple replicas.")
    wk.add_argument("--id", default=None, help="Worker id (default: host-pid)")
    wk.add_argument("--queue", default="runs/queue")
    wk.add_argument("--lease", type=float, default=60.0, help="Lease seconds; renewed every third of it")
    wk.add_argument("--forever", action="store_true", help="Keep polling instead of exiting when the queue is empty")

    con = sub.add_parser("console", help="Open the live investigation console in the browser.")
    con.add_argument("--port", type=int, default=8765)
    con.add_argument("--no-browser", action="store_true")
    return parser


def _settings(args) -> Settings:
    overrides = {"llm_mode": args.mode} if getattr(args, "mode", None) else {}
    return Settings(**overrides)


async def _investigate(args) -> None:
    from incident_investigator.application.service import investigate

    settings = _settings(args)
    caps = BudgetCaps(rounds=args.rounds, tool_calls=args.tool_calls)
    result = await investigate(scenario_path(args.scenario), settings, system=args.system, caps=caps,
                               runner=runner_for(args.system))
    r, usage = result.report, result.ctx.state.usage
    print(f"{r.incident_id}: {r.verdict.upper()}  ({result.run_dir})")
    if r.root_cause:
        print(f"root cause: {r.root_cause.category} on {r.root_cause.service}")
    for h in r.hypotheses[:4]:
        print(f"  {h.id} P={h.probability:.2f} {h.category} on {h.service}: {h.statement}")
    print(f"rounds={usage.rounds} tool_calls={usage.tool_calls} tokens={usage.tokens} wall={usage.wall_seconds:.0f}s")


async def _eval(args) -> None:
    from incident_investigator.evaluation.runner import run_batch, scored_scenarios

    settings = _settings(args)
    scenarios = args.scenarios.split(",") if args.scenarios else scored_scenarios()
    systems = args.systems.split(",")
    total = len(scenarios) * len(systems) * args.repeats
    print(f"{total} runs: {len(scenarios)} scenarios x {systems} x {args.repeats} repeats, mode={settings.llm_mode}")
    done = []

    def progress(g) -> None:
        done.append(g)
        print(f"  [{len(done)}/{total}] {g.scenario} {g.system}: {g.outcome} ({g.verdict}) "
              f"tokens={g.input_tokens + g.output_tokens} {g.latency_s:.0f}s")

    caps = BudgetCaps(wall_seconds=args.wall_seconds, tokens=args.tokens, tool_calls=args.tool_calls)
    print(f"caps: {caps.model_dump()} thinking={settings.llm_thinking} effort={settings.llm_reasoning_effort or 'provider default'}")
    await run_batch(args.batch, scenarios, systems, args.repeats, settings, concurrency=args.concurrency,
                    caps=caps, on_done=progress)
    print((Path("docs/eval") / args.batch / "results.md").read_text())


async def _itbench(args) -> None:
    from incident_investigator.application.service import investigate
    from incident_investigator.evaluation import itbench

    if args.action == "import":
        for n in args.scenarios:
            print("imported", itbench.import_scenario(n))
        return
    settings, sem, rows = Settings(), asyncio.Semaphore(args.concurrency), []
    systems = args.systems.split(",")

    async def one(n: int, system: str) -> None:
        async with sem:
            run_id = f"itbench-{n:03d}" + ("" if system == "multi-agent" else f"-{system}")
            result = await investigate(itbench.OUT / f"itb-{n:03d}", settings, run_id=run_id, system=system,
                                       runner=runner_for(system),
                                       caps=BudgetCaps(wall_seconds=1800, tokens=1_500_000, tool_calls=args.tool_calls))
            rows.append(itbench.compare(result.run_dir, n) | {"system": system, "tokens": result.ctx.state.usage.tokens,
                                                              "wall_s": round(result.ctx.state.usage.wall_seconds)})
            print(rows[-1])

    await asyncio.gather(*(one(n, system) for system in systems for n in args.scenarios))
    out = Path("docs/itbench")
    out.mkdir(parents=True, exist_ok=True)
    for system in systems:
        lines = [f"# ITBench-Lite runs: {system}", "",
                 "| Scenario | Injected fault | Verdict | Named service | Matches fault entity | Category | Tokens | Wall (s) |",
                 "|---|---|---|---|---|---|---|---|"]
        for r in sorted((r for r in rows if r["system"] == system), key=lambda r: r["scenario"]):
            lines.append(f"| {r['scenario']} | {r['fault'][:90]} | {r['verdict']} | {r['named_service']} | "
                         f"{'yes' if r['service_match'] else 'no'} | {r['category']} | {r['tokens']:,} | {r['wall_s']} |")
        (out / f"{system}.md").write_text("\n".join(lines) + "\n")
        print("\n".join(lines))


def _enqueue(args) -> None:
    from datetime import UTC, datetime

    from incident_investigator.infrastructure.queue import JsonFileQueue

    queue = JsonFileQueue(Path(args.queue))
    for name in args.scenarios:
        path = scenario_path(name)
        run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S%f}-{path.name}-{args.system}"
        job_id = queue.enqueue({"scenario": str(path), "run_id": run_id, "system": args.system})
        print(f"queued {job_id}: {path.name} ({args.system}) -> runs/{run_id}")
    print(queue.counts())


async def _worker(args) -> None:
    import os
    import socket

    from incident_investigator.application.worker import work
    from incident_investigator.infrastructure.queue import JsonFileQueue

    worker = args.id or f"{socket.gethostname()}-{os.getpid()}"
    logging.getLogger("incident_investigator").setLevel(logging.INFO)
    done = await work(JsonFileQueue(Path(args.queue)), Settings(), worker, lease=args.lease, forever=args.forever)
    print(f"{worker}: processed {done} runs")


def _tracing(settings: Settings) -> None:
    from incident_investigator.infrastructure.telemetry import setup_tracing

    setup_tracing(settings.runs_dir / "traces.jsonl")


def _console(args) -> None:
    import threading
    import webbrowser

    import uvicorn

    from incident_investigator.interface.console.app import build_app

    url = f"http://127.0.0.1:{args.port}"
    print(f"Console at {url} (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(build_app(Settings()), host="127.0.0.1", port=args.port, log_level="warning")


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("agent_framework").setLevel(logging.CRITICAL)
    if args.command in ("investigate", "eval", "console", "worker"):
        _tracing(Settings())
    if args.command == "investigate":
        asyncio.run(_investigate(args))
    elif args.command == "eval":
        asyncio.run(_eval(args))
    elif args.command == "itbench":
        asyncio.run(_itbench(args))
    elif args.command == "enqueue":
        _enqueue(args)
    elif args.command == "worker":
        asyncio.run(_worker(args))
    elif args.command == "console":
        _console(args)
    else:
        parser.print_help()
