"""The investigation console: start runs, watch them live, replay past ones.

Everything the page shows comes from the event stream (runs/<id>/events.jsonl, or the live bus of a
run started from this server), so a live view and a replay of the same run cannot disagree.
"""

import asyncio
import json
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel

from incident_investigator.application.run_context import EventBus
from incident_investigator.application.systems import SystemName, runner_for
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.infrastructure.run_store import list_runs, read_events
from incident_investigator.interface.console import alertmanager, auth
from incident_investigator.simulation import scenarios

ITBENCH = Path("data/itbench")
# Recorded runs shipped with the repo, so the site can replay real investigations with no API key.
DEMO_RUNS = Path("data/demo-runs")
STATIC = files("incident_investigator.interface.console") / "static"
# Demo sets. The held-out evaluation worlds (hx-*) are never offered: no one should see them before the final run.
SETS = (("Synthetic", None, ("sc-", "dev-")), ("ITBench-Lite (real telemetry)", ITBENCH, ("itb-",)))


def _listed(root: Path | None, prefixes: tuple[str, ...]) -> list[Path]:
    """A set's scenario directories. The synthetic set (root None) comes from the repository's data/scenarios and
    the demo worlds shipped in the package."""
    if root is None:
        return scenarios.available(prefixes)
    if not root.exists():
        return []
    return sorted(p for p in root.iterdir() if p.name.startswith(prefixes) and (p / "incident.json").exists())


class StartRun(BaseModel):
    scenario: str
    system: SystemName = "single-verified"
    rounds: int = 3
    # Thinking off: answers in about half the time, for live demos. Evaluations always run with thinking on.
    fast: bool = False


ARMS = (("single-agent", "Single agent"), ("single-verified", "Single + critic"), ("hybrid", "Hybrid"),
        ("multi-agent", "Multi-agent team"))


def summarise_results(batch: Path, itbench_batch: Path) -> dict:
    """Per-arm accuracy (with a scenario bootstrap CI), accuracy by kind of truth, cost multiples, the pre-registered
    decisions, and the real-telemetry tallies."""
    import random
    import statistics

    if not (batch / "grades.jsonl").exists():
        return {}
    rows = [json.loads(line) for line in (batch / "grades.jsonl").read_text().splitlines() if line.strip()]
    rng, arms = random.Random(7), []
    base = [r for r in rows if r["system"] == "single-agent"]
    cost = lambda rs, f: statistics.fmean(f(r) for r in rs)  # noqa: E731
    for key, label in ARMS:
        g = [r for r in rows if r["system"] == key]
        if not g:
            continue
        by_scenario: dict[str, list[float]] = {}
        for r in g:
            by_scenario.setdefault(r["scenario"], []).append(r["score_strict"])
        means = [statistics.fmean(v) for v in by_scenario.values()]
        boots = sorted(statistics.fmean(rng.choices(means, k=len(means))) for _ in range(4000))
        truth = lambda kind: statistics.fmean(r["score_strict"] for r in g if r["expected_verdict"] == kind)  # noqa: E731
        wrong = [1.0 if (r["verdict"] == "conclusive" and r["outcome_v2"] != "MATCH" and r["expected_verdict"] == "conclusive")
                 or r["outcome_v2"] == "FAIL" else 0.0 for r in g]
        arms.append({
            "key": key, "label": label, "runs": len(g), "strict": round(statistics.fmean(r["score_strict"] for r in g), 3),
            "ci": [round(boots[100], 3), round(boots[3899], 3)],
            "calibrated": round(statistics.fmean(r["score_calibrated"] for r in g), 3),
            "confident_wrong": round(statistics.fmean(wrong), 3),
            "by_truth": {k: round(truth(k), 3) for k in ("conclusive", "no_incident", "inconclusive")},
            "calls_ratio": round(cost(g, lambda r: r["model_calls"]) / cost(base, lambda r: r["model_calls"]), 2),
            "tokens_ratio": round(cost(g, lambda r: r["input_tokens"] + r["output_tokens"])
                                  / cost(base, lambda r: r["input_tokens"] + r["output_tokens"]), 2),
            "output_ratio": round(cost(g, lambda r: r["output_tokens"]) / cost(base, lambda r: r["output_tokens"]), 2),
            "calls": round(cost(g, lambda r: r["model_calls"]), 1),
            "tool_calls": round(cost(g, lambda r: r["tool_calls"]), 1), "latency_s": round(cost(g, lambda r: r["latency_s"])),
            "recall": round(statistics.fmean(r["key_evidence_recall"] for r in g if r["key_evidence_recall"] is not None), 2),
            "capped": sum(r["termination_reason"].startswith("budget") for r in g)})
    decisions = []
    analysis = batch / "analysis.json"
    if analysis.exists():
        for name, c in json.loads(analysis.read_text())["metrics"].get("score_strict", {}).items():
            if c["kind"] == "primary":
                decisions.append({"contrast": name, "estimate": c["estimate"], "ci95": c["ci95"], "decision": c["decision"]})
    itb = {}
    grades = itbench_batch / "grades.jsonl"
    if grades.exists():
        new = {f"itb-{n:03d}" for n in (2, 4, 5, 6, 7, 8, 9, 12, 13, 14, 15)}
        for line in grades.read_text().splitlines():
            r = json.loads(line)
            if r["scenario"] in new:
                t = itb.setdefault(r["system"], {"scenarios": 0, "strict": 0, "flag_target_strict": 0})
                target = set(r.get("entities") or []) - {"flagd"}
                t["scenarios"] += 1
                t["strict"] += bool(r.get("strict"))
                t["flag_target_strict"] += bool(r.get("strict")) and r.get("named_service") in target
    worlds = len({r["scenario"] for r in rows})
    return {"runs": len(rows), "worlds": worlds, "repeats": len(rows) // max(1, worlds * len(arms)), "arms": arms,
            "decisions": decisions, "itbench": itb}


def scenario_dir(name: str) -> Path | None:
    for _, root, prefixes in SETS:
        for d in _listed(root, prefixes):
            if d.name == name:
                return d
    return None


def build_app(settings: Settings | None = None, *, follow_timeout: float = 600.0) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="Incident investigation console")
    auth.install(app, settings)  # optional; off unless CONSOLE_AUTH_* is set
    live: dict[str, EventBus] = {}
    tasks: dict[str, asyncio.Task] = {}

    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
    from incident_investigator.interface.console.feedback import make_router as feedback_router
    app.include_router(feedback_router(settings, DEMO_RUNS))  # GET/POST /api/runs/{id}/feedback

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return (STATIC / "app.html").read_text()

    @app.get("/api/status")
    async def status() -> dict:
        """Whether live investigations can run (an LLM key is set), or the site is replay-only."""
        live = settings.live_ready
        return {"live": live, "model": settings.llm_model, "thinking": settings.llm_thinking,
                "reason": None if live else (
                    "LLM_API_KEY or LLM_MODEL is not set, so the site can replay recorded runs but not start new ones."
                    if DEMO_RUNS.exists() else
                    "LLM_API_KEY or LLM_MODEL is not set, so no investigation can start. The recorded demo runs and "
                    "results ship with the repository and the Docker image, not the pip package.")}

    @app.get("/api/scenarios")
    async def scenarios() -> list[dict]:
        out = []
        for label, root, prefixes in SETS:
            for d in _listed(root, prefixes):
                inc = json.loads((d / "incident.json").read_text())
                out.append({"name": d.name, "set": label, "incident_id": inc["id"], "title": inc["title"],
                            "severity": inc["severity"], "description": inc.get("description", ""),
                            "services": inc.get("affected_services", []),
                            "impact_started_at": inc.get("impact_started_at")})
        return out

    @app.get("/api/runs")
    async def runs() -> list[dict]:
        items = []
        for root in (settings.runs_dir, DEMO_RUNS):
            if root.exists():
                items += [i | {"_root": str(root), "recorded": root == DEMO_RUNS} for i in list_runs(root)]
        for item in items:
            root = Path(item.pop("_root"))
            item["live"] = item["run_id"] in live or not (root / item["run_id"] / "report.json").exists()
            report = root / item["run_id"] / "report.json"
            if report.exists():
                r = json.loads(report.read_text())
                item["verdict"] = r["verdict"]
                item["root_cause"] = r.get("root_cause")
        return items

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str) -> list[dict]:
        if run_id in live:
            return [e.model_dump(mode="json") for e in live[run_id].events]
        run_dir = _run_dir(run_id)
        return [e.model_dump(mode="json") for e in read_events(run_dir)]

    @app.get("/api/runs/{run_id}/stream", response_class=EventSourceResponse)
    async def stream(run_id: str):
        if run_id in live:
            queue = live[run_id].subscribe()
            while (event := await queue.get()) is not None:
                yield ServerSentEvent(data=event.model_dump(mode="json"), event="event", id=str(event.seq))
        else:
            # A run in another process (a worker, another console replica): follow its log until it finishes.
            run_dir, sent, idle = _run_dir(run_id), 0, 0.0
            while True:
                events = read_events(run_dir)
                for event in events[sent:]:
                    yield ServerSentEvent(data=event.model_dump(mode="json"), event="event", id=str(event.seq))
                sent = len(events)
                if (run_dir / "report.json").exists() or idle > follow_timeout:
                    break
                await asyncio.sleep(0.5)
                idle = idle + 0.5 if len(read_events(run_dir)) == sent else 0.0
        yield ServerSentEvent(data={"run_id": run_id}, event="end")

    @app.get("/api/runs/{run_id}/report")
    async def report(run_id: str) -> dict:
        path = _run_dir(run_id) / "report.json"
        if not path.exists():
            raise HTTPException(404, "report not ready")
        return json.loads(path.read_text())

    @app.get("/results")
    async def results_page() -> RedirectResponse:
        return RedirectResponse("/#results")  # the results are a tab of the one app page

    @app.get("/api/results")
    async def results() -> dict:
        """The pre-registered sample run, computed from its committed grade files (never hand-copied numbers)."""
        return summarise_results(Path("docs/eval/sample-hx"), Path("docs/itbench/sample-itb"))

    @app.get("/api/eval")
    async def eval_results() -> dict:
        path = Path("docs/eval/results.json")
        return json.loads(path.read_text()) if path.exists() else {}

    @app.post("/api/runs")
    async def start(body: StartRun) -> dict:
        from incident_investigator.application.service import investigate

        if not settings.live_ready and settings.llm_mode != "replay":
            raise HTTPException(400, "Live investigations need an LLM key and model: set LLM_API_KEY and LLM_MODEL in .env, then restart.")
        scenario = scenario_dir(body.scenario)
        if scenario is None:
            raise HTTPException(404, f"unknown scenario {body.scenario}")
        incident_id = json.loads((scenario / "incident.json").read_text())["id"]
        run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{incident_id}-{body.system}"
        bus = EventBus(run_id)
        live[run_id] = bus

        async def go() -> None:
            try:
                # Fast only flips a thinking switch the provider is already configured for.
                fast = body.fast and settings.llm_thinking is not None
                run_settings = settings.model_copy(update={"llm_thinking": "disabled"}) if fast else settings
                await investigate(scenario, run_settings, system=body.system, caps=BudgetCaps(rounds=body.rounds),
                                  run_id=run_id, bus=bus, runner=runner_for(body.system))
            finally:
                bus.close()
                live.pop(run_id, None)

        tasks[run_id] = asyncio.create_task(go())
        return {"run_id": run_id}

    async def start_live(incident) -> str:
        """Start a live investigation of an alert-built incident (the Alertmanager webhook)."""
        from incident_investigator.application.service import investigate_live

        run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{incident.id}-single-verified"
        bus = EventBus(run_id)
        live[run_id] = bus

        async def go() -> None:
            try:
                # Alerts get the shipped default (single investigator + critic), which needs no experiments extra.
                await investigate_live(incident, settings, system="single-verified", run_id=run_id, bus=bus,
                                       meta_extra={"source": "alertmanager"})
            finally:
                bus.close()
                live.pop(run_id, None)
                intake.finished()

        tasks[run_id] = asyncio.create_task(go())
        return run_id

    def catalog():
        from incident_investigator.application.service import load_catalog

        return load_catalog(settings)

    am_router, intake = alertmanager.router(settings, start_live, catalog)
    app.include_router(am_router)

    def _run_dir(run_id: str) -> Path:
        if ".." in run_id or "/" in run_id:
            raise HTTPException(404, f"unknown run {run_id}")
        for root in (settings.runs_dir, DEMO_RUNS):
            if (root / run_id / "events.jsonl").exists():
                return root / run_id
        raise HTTPException(404, f"unknown run {run_id}")

    return app
