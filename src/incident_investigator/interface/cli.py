"""Command-line entry point."""

import argparse
import json
import asyncio
import logging
from pathlib import Path

from incident_investigator import __version__
from incident_investigator.application.systems import SYSTEMS, runner_for
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps

HOST_HELP = ("Bind address (default 127.0.0.1). Use 0.0.0.0 in a container or to listen on every interface; "
             "set CONSOLE_AUTH_TOKEN or CONSOLE_AUTH_USERNAME/PASSWORD first, as the console has no auth otherwise.")


def scenario_path(name: str) -> Path:
    from incident_investigator.simulation import scenarios

    if found := scenarios.find(name):
        return found
    names = ", ".join(p.name for p in scenarios.available()) or "none"
    raise SystemExit(f"Scenario not found: {name}. Available here: {names}. For your own systems, use --live --alert "
                     f"(docs/CONNECTORS.md).")


def _cap_args(p: argparse.ArgumentParser) -> None:
    """The same per-run caps for every command that compares systems."""
    p.add_argument("--rounds", type=int, default=3, help="Round cap (multi-agent) / verification cap")
    p.add_argument("--tool-calls", type=int, default=40, help="Per-run data tool-call cap")
    p.add_argument("--tokens", type=int, default=800_000, help="Per-run token cap")
    p.add_argument("--wall-seconds", type=float, default=600.0, help="Per-run wall-time cap")
    p.add_argument("--web-searches", type=int, default=2, help="Per-run web-search cap (0 disables)")
    p.add_argument("--extension", action="store_true", help="Allow a 4th multi-agent round earned by progress")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="investigator", description=(
        "Self-hostable AI incident investigator: one investigator plus an independent verifier, over your "
        "observability and change sources. Try it on a bundled demo world: investigator investigate dev-01"))
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    inv = sub.add_parser("investigate", help="Investigate one scenario (or, with --live, one alert) and write a "
                                             "report under runs/.")
    inv.add_argument("scenario", nargs="?", help="Demo world (dev-01, dev-02, dev-03), a name under data/scenarios, "
                                                 "or a path")
    inv.add_argument("--live", action="store_true",
                     help="Investigate --alert against the live sources configured in .env (docs/CONNECTORS.md)")
    inv.add_argument("--alert", help="With --live: an incident JSON file, or an Alertmanager webhook payload")
    inv.add_argument("--system", choices=list(SYSTEMS), default="single-verified")
    inv.add_argument("--mode", choices=["live", "record", "replay"], help="Override LLM_MODE")
    inv.add_argument("--rounds", type=int, default=3, help="Round cap (multi-agent)")
    inv.add_argument("--tool-calls", type=int, default=40, help="Tool-call cap")

    ev = sub.add_parser("eval", help="Run scored scenarios (repository data) on one or more systems and grade them.")
    ev.add_argument("--batch", required=True, help="Batch name; results go to docs/eval/<batch>/")
    ev.add_argument("--scenarios", help="Comma-separated scenario names (default: all sc-*)")
    ev.add_argument("--systems", default="single-verified,single-agent", help=f"Comma-separated: {', '.join(SYSTEMS)}")
    ev.add_argument("--repeats", type=int, default=1)
    ev.add_argument("--concurrency", type=int, default=4)
    ev.add_argument("--shuffle-seed", help="Shuffle the jobs inside each repeat with this seed (default: fixed order)")
    ev.add_argument("--first-repeat", type=int, default=1, help="Number of the first repeat (to run one repeat per batch)")
    ev.add_argument("--sealed", action="store_true", help="Refuse to start unless the run is sealed: no web search, "
                    "no real Slack, no persistent knowledge base, record mode with one cache per run")
    _cap_args(ev)
    ev.add_argument("--mode", choices=["live", "record", "replay"], default="record",
                    help="record (default) stores LLM responses so the batch can be replayed offline")

    itb = sub.add_parser("itbench", help="ITBench-Lite: select, import and run real-telemetry scenarios.")
    itb.add_argument("action", choices=["select", "import", "run"])
    itb.add_argument("scenarios", nargs="*", type=int, help="ITBench SRE scenario numbers (import, run)")
    itb.add_argument("--wanted", type=int, default=12, help="select: how many scenarios to keep")
    itb.add_argument("--batch", default="itbench", help="run: results go to docs/itbench/<batch>/")
    itb.add_argument("--systems", default="single-verified", help=f"Comma-separated: {', '.join(SYSTEMS)}")
    itb.add_argument("--repeats", type=int, default=1)
    itb.add_argument("--concurrency", type=int, default=2)
    itb.add_argument("--shuffle-seed", help="Shuffle the jobs inside each repeat with this seed (default: fixed order)")
    itb.add_argument("--first-repeat", type=int, default=1, help="Number of the first repeat (to run one repeat per batch)")
    itb.add_argument("--sealed", action="store_true", help="As for eval")
    _cap_args(itb)

    enq = sub.add_parser("enqueue", help="Queue scenario investigations for worker processes.")
    enq.add_argument("scenarios", nargs="+", help="Scenario names or paths")
    enq.add_argument("--system", choices=list(SYSTEMS), default="single-verified")
    enq.add_argument("--queue", default="runs/queue")

    wk = sub.add_parser("worker", help="Process queued investigations; run several for multiple replicas.")
    wk.add_argument("--id", default=None, help="Worker id (default: host-pid)")
    wk.add_argument("--queue", default="runs/queue")
    wk.add_argument("--lease", type=float, default=60.0, help="Lease seconds; renewed every third of it")
    wk.add_argument("--forever", action="store_true", help="Keep polling instead of exiting when the queue is empty")

    up = sub.add_parser("up", help="One command: create .env if needed, start the site and open it in the browser.")
    up.add_argument("--port", type=int, default=0, help="Port (default: the first free one from 8765)")
    up.add_argument("--host", default="127.0.0.1", help=HOST_HELP)
    up.add_argument("--no-browser", action="store_true")

    rv = sub.add_parser("review", help="Summarise recent runs: verdicts, feedback, failing sources, cost.")
    rv.add_argument("--since", default="24h", help="Window, e.g. 90m, 24h, 7d (default 24h)")
    rv.add_argument("--post", action="store_true",
                    help="Also post it to Slack: SLACK_SHADOW_CHANNEL_ID if set, else SLACK_CHANNEL_ID")

    fb = sub.add_parser("feedback", help="Human feedback on runs.")
    fb_sub = fb.add_subparsers(dest="feedback_command", required=True)
    fx = fb_sub.add_parser("export", help="Write corrected runs as candidate evaluation cases for a person to review.")
    fx.add_argument("--out", required=True, help="Review folder (refused under data/; nothing is added to the eval set)")

    con = sub.add_parser("console", help="Open the live investigation console in the browser.")
    con.add_argument("--port", type=int, default=8765)
    con.add_argument("--host", default="127.0.0.1", help=HOST_HELP)
    con.add_argument("--no-browser", action="store_true")
    return parser


def _settings(args) -> Settings:
    overrides = {"llm_mode": args.mode} if getattr(args, "mode", None) else {}
    return Settings(**overrides)


async def _investigate(args) -> None:
    from incident_investigator.application.service import investigate

    settings = _settings(args)
    caps = BudgetCaps(rounds=args.rounds, tool_calls=args.tool_calls)
    if args.live:
        from incident_investigator.sdk import Investigator

        if not args.alert or args.scenario:
            raise SystemExit("--live investigates an alert: pass --alert FILE and no scenario.")
        result = await Investigator(settings=settings, system=args.system, caps=caps).run(Path(args.alert))
    elif not args.scenario or args.alert:
        raise SystemExit("Pass a scenario, or --live --alert FILE.")
    else:
        result = await investigate(scenario_path(args.scenario), settings, system=args.system, caps=caps,
                                   runner=runner_for(args.system))
    r, usage = result.report, result.ctx.state.usage
    print(f"{r.incident_id}: {r.verdict.upper()}  ({result.run_dir})")
    if r.root_cause:
        print(f"root cause: {r.root_cause.category} on {r.root_cause.service}")
    for h in r.hypotheses[:4]:
        print(f"  {h.id} P={h.probability:.2f} {h.category} on {h.service}: {h.statement}")
    print(f"rounds={usage.rounds} tool_calls={usage.tool_calls} tokens={usage.tokens} wall={usage.wall_seconds:.0f}s")


def _check_sealed(args, settings) -> None:
    from incident_investigator.evaluation.runner import unsealed

    caps = BudgetCaps(wall_seconds=args.wall_seconds) if getattr(args, "wall_seconds", None) else None
    if getattr(args, "sealed", False) and (problems := unsealed(settings, caps)):
        raise SystemExit("not sealed:\n  " + "\n  ".join(problems))


async def _eval(args) -> None:
    from incident_investigator.evaluation.runner import run_batch, scored_scenarios

    settings = _settings(args)
    _check_sealed(args, settings)
    scenarios = args.scenarios.split(",") if args.scenarios else scored_scenarios()
    systems = args.systems.split(",")
    total = len(scenarios) * len(systems) * args.repeats
    print(f"{total} runs: {len(scenarios)} scenarios x {systems} x {args.repeats} repeats, mode={settings.llm_mode}")
    done = []

    def progress(g) -> None:
        done.append(g)
        print(f"  [{len(done)}/{total}] {g.scenario} {g.system}: {g.outcome} ({g.verdict}) "
              f"tokens={g.input_tokens + g.output_tokens} {g.latency_s:.0f}s")

    caps = BudgetCaps(rounds=args.rounds, tool_calls=args.tool_calls, tokens=args.tokens,
                      wall_seconds=args.wall_seconds, web_searches=args.web_searches, extension=args.extension)
    print(f"caps: {caps.model_dump()} thinking={settings.llm_thinking} effort={settings.llm_reasoning_effort or 'provider default'}")
    await run_batch(args.batch, scenarios, systems, args.repeats, settings, concurrency=args.concurrency,
                    caps=caps, on_done=progress, shuffle_seed=args.shuffle_seed, first_repeat=args.first_repeat)
    print((Path("docs/eval") / args.batch / "results.md").read_text())


async def _itbench(args) -> None:
    from incident_investigator.application.service import investigate
    from incident_investigator.evaluation import itbench

    if args.action == "import":
        for n in args.scenarios:
            print("imported", itbench.import_scenario(n))
        return
    if args.action == "select":
        kept, skipped = itbench.select(args.wanted)
        lines = ["# ITBench-Lite selection", "", f"Rule: ascending scenario numbers, skip {list(itbench.CONTAMINATED)}, "
                 f"keep the first {args.wanted} that import with a firing app alert and a root-cause group.", "",
                 f"Kept: {kept}", "", "Skipped:"] + [f"- {n}: {why}" for n, why in skipped]
        Path("docs/itbench").mkdir(parents=True, exist_ok=True)
        Path("docs/itbench/selection.md").write_text("\n".join(lines) + "\n")
        print("\n".join(lines))
        return
    settings, sem = Settings(), asyncio.Semaphore(args.concurrency)
    _check_sealed(args, settings)
    systems, batch = args.systems.split(","), args.batch
    caps = BudgetCaps(rounds=args.rounds, tool_calls=args.tool_calls, tokens=args.tokens,
                      wall_seconds=args.wall_seconds, web_searches=args.web_searches, extension=args.extension)
    print(f"{len(args.scenarios) * len(systems) * args.repeats} runs; caps: {caps.model_dump()} "
          f"thinking={settings.llm_thinking} effort={settings.llm_reasoning_effort or 'provider default'}")
    out = Path("docs/itbench") / batch
    out.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []

    async def one(n: int, system: str, r: int) -> None:
        async with sem:
            run_id = f"{batch}-itb-{n:03d}-{system}-r{r}"
            try:
                result = await investigate(itbench.OUT / f"itb-{n:03d}", settings, run_id=run_id, system=system,
                                           runner=runner_for(system), caps=caps, knowledge="ephemeral",
                                           meta_extra={"batch": batch, "concurrency": args.concurrency, "repeat": r})
                usage = result.ctx.state.usage
                row = itbench.compare(result.run_dir, n) | {"tokens": usage.tokens, "tool_calls": usage.tool_calls,
                                                            "wall_s": round(usage.wall_seconds)}
            except Exception as exc:  # scored as a miss, never dropped
                row = {"scenario": f"itb-{n:03d}", "verdict": "crash", "strict": False, "service_hit": False,
                       "category_hit": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
            row |= {"system": system, "repeat": r, "run_id": run_id}
            rows.append(row)
            with (out / "grades.jsonl").open("a") as f:
                f.write(json.dumps(row) + "\n")
            print(f"  {run_id}: strict={row['strict']} service={row['service_hit']} {row.get('named_service', '')}")

    # Interleaved like the scored batches: repeats outer, then scenario and system (shuffled with --shuffle-seed).
    from incident_investigator.evaluation.runner import ordered

    jobs = ordered([(n, system, r) for r in range(args.first_repeat, args.first_repeat + args.repeats) for n in args.scenarios for system in systems],
                   args.shuffle_seed)
    await asyncio.gather(*(one(n, system, r) for n, system, r in jobs))
    lines = [f"# ITBench-Lite: {batch}", "", "| System | Strict | Service in fault entity | Category matches | "
             "Conclusive | Mean tokens |", "|---|---|---|---|---|---|"]
    for system in systems:
        rs = [r for r in rows if r["system"] == system]
        mean = lambda key, rs=rs: sum(bool(r.get(key)) for r in rs) / len(rs)  # noqa: E731
        tokens = sum(r.get("tokens", 0) for r in rs) / len(rs)
        lines.append(f"| {system} | {mean('strict'):.2f} | {mean('service_hit'):.2f} | {mean('category_hit'):.2f} | "
                     f"{sum(r['verdict'] == 'conclusive' for r in rs) / len(rs):.2f} | {tokens:,.0f} |")
    floor = {r["scenario"]: r.get("alert_service_floor") for r in rows if "alert_service_floor" in r}
    lines += ["", f"Alert-service floor (naming the first alerting service would hit the fault entity): "
              f"{sum(map(bool, floor.values()))}/{len(floor)} scenarios."]
    (out / "results.md").write_text("\n".join(lines) + "\n")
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


def _review(args) -> None:
    from incident_investigator.application.review import run_review

    try:
        text, posted = run_review(Settings(), args.since, post=args.post)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(text, end="")
    if posted:
        print(f"\n{posted}")


def _feedback(args) -> None:
    from incident_investigator.application.feedback import ProtectedPathError
    from incident_investigator.evaluation.candidates import export_corrections

    try:
        cases = export_corrections(Settings().runs_dir, Path(args.out))
    except ProtectedPathError as exc:
        raise SystemExit(str(exc)) from None
    for case in cases:
        print(f"wrote {case}")
    print(f"{len(cases)} corrected run(s) exported as candidates. Review each one, build its scenario world, and only "
          "then copy it into the evaluation set by hand.")


def _tracing(settings: Settings) -> None:
    try:
        from incident_investigator.infrastructure.telemetry import setup_tracing
    except ModuleNotFoundError:  # the otel extra is not installed: run without agent traces
        logging.getLogger(__name__).info("opentelemetry-sdk is not installed; agent traces are off")
        return
    setup_tracing(settings.runs_dir / "traces.jsonl")


def _up(args) -> None:
    """First-run path: no key needed to look around, one prompt to investigate live."""
    import getpass
    import socket
    import sys

    env, example = Path(".env"), Path(".env.example")
    if not env.exists() and example.exists():
        text = example.read_text()
        key = base_url = model = ""
        if sys.stdin.isatty():
            print("First run: an LLM key lets you start live investigations (any OpenAI-compatible endpoint).")
            print("Press Enter to skip and use replay-only mode.")
            key = getpass.getpass("LLM_API_KEY: ").strip()
            if key:
                base_url = input("LLM_BASE_URL [https://api.openai.com/v1]: ").strip()
                model = input("LLM_MODEL (model id at that endpoint): ").strip()
        text = text.replace("LLM_API_KEY=your-llm-api-key", f"LLM_API_KEY={key}")
        if base_url:
            text = text.replace("LLM_BASE_URL=\n", f"LLM_BASE_URL={base_url}\n", 1)
        if model:
            text = text.replace("LLM_MODEL=\n", f"LLM_MODEL={model}\n", 1)
        env.write_text(text)
        print(f"Wrote .env{' with your key' if key else ' (replay-only; add LLM_API_KEY later to run live)'}.")
    port = args.port
    if not port:
        for candidate in range(8765, 8800):
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", candidate)) != 0:
                    port = candidate
                    break
    settings = Settings()
    live = settings.live_ready
    print(f"Mode: {f'live investigations with {settings.llm_model}' if live else 'replay-only (recorded runs)'}")
    print("Architecture, results and the dataset are tabs in that page.")
    args.port = port
    _console(args)


def _console(args) -> None:
    import threading
    import webbrowser

    import uvicorn

    from incident_investigator.interface.console.app import build_app
    from incident_investigator.interface.console.auth import auth_configured

    settings = Settings()
    host = getattr(args, "host", "127.0.0.1")
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{args.port}"
    print(f"Console at {url} (Ctrl+C to stop)")
    if host not in ("127.0.0.1", "localhost", "::1") and not auth_configured(settings):
        print(f"WARNING: listening on {host} with no console auth. Anyone who can reach this port can read runs "
              "and start investigations on your LLM key. Set CONSOLE_AUTH_TOKEN (see docs/SELF_HOSTING.md).")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(build_app(settings), host=host, port=args.port, log_level="warning")


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("agent_framework").setLevel(logging.CRITICAL)
    # httpx logs full request URLs at INFO, and the hosted web-search MCP URL carries its API key in the path.
    # Keep these loggers at WARNING even when someone raises the root level for debugging.
    for name in ("httpx", "httpcore", "mcp"):
        logging.getLogger(name).setLevel(logging.WARNING)
    if args.command in ("investigate", "eval", "console", "worker", "up"):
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
    elif args.command == "review":
        _review(args)
    elif args.command == "feedback":
        _feedback(args)
    elif args.command == "console":
        _console(args)
    elif args.command == "up":
        _up(args)
    else:
        parser.print_help()
