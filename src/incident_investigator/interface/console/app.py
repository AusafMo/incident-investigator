"""The investigation console: start runs, watch them live, replay past ones.

Everything the page shows comes from the event stream (runs/<id>/events.jsonl, or the live bus of a
run started from this server), so a live view and a replay of the same run cannot disagree.
"""

import asyncio
import json
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel

from incident_investigator.application.run_context import EventBus
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.infrastructure.run_store import list_runs, read_events

SCENARIOS = Path("data/scenarios")


class StartRun(BaseModel):
    scenario: str
    system: Literal["multi-agent", "single-agent"] = "multi-agent"
    rounds: int = 3


def build_app(settings: Settings | None = None, *, follow_timeout: float = 600.0) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="Incident investigation console")
    live: dict[str, EventBus] = {}
    tasks: dict[str, asyncio.Task] = {}

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return (files("incident_investigator.interface.console") / "static" / "index.html").read_text()

    @app.get("/api/scenarios")
    async def scenarios() -> list[dict]:
        out = []
        for d in sorted(p for p in SCENARIOS.iterdir() if (p / "incident.json").exists()):
            inc = json.loads((d / "incident.json").read_text())
            out.append({"name": d.name, "incident_id": inc["id"], "title": inc["title"], "severity": inc["severity"]})
        return out

    @app.get("/api/runs")
    async def runs() -> list[dict]:
        items = list_runs(settings.runs_dir) if settings.runs_dir.exists() else []
        for item in items:
            item["live"] = item["run_id"] in live or not (settings.runs_dir / item["run_id"] / "report.json").exists()
            report = settings.runs_dir / item["run_id"] / "report.json"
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

    @app.get("/api/eval")
    async def eval_results() -> dict:
        path = Path("docs/eval/results.json")
        return json.loads(path.read_text()) if path.exists() else {}

    @app.post("/api/runs")
    async def start(body: StartRun) -> dict:
        from incident_investigator.application.service import investigate

        scenario = SCENARIOS / body.scenario
        if not (scenario / "incident.json").exists():
            raise HTTPException(404, f"unknown scenario {body.scenario}")
        incident_id = json.loads((scenario / "incident.json").read_text())["id"]
        run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{incident_id}-{body.system}"
        bus = EventBus(run_id)
        live[run_id] = bus
        runner = {}
        if body.system == "single-agent":
            from incident_investigator.application.baseline import run_single_agent
            runner = {"runner": run_single_agent}

        async def go() -> None:
            try:
                await investigate(scenario, settings, system=body.system, caps=BudgetCaps(rounds=body.rounds),
                                  run_id=run_id, bus=bus, **runner)
            finally:
                bus.close()
                live.pop(run_id, None)

        tasks[run_id] = asyncio.create_task(go())
        return {"run_id": run_id}

    def _run_dir(run_id: str) -> Path:
        run_dir = settings.runs_dir / run_id
        if not (run_dir / "events.jsonl").exists() or ".." in run_id:
            raise HTTPException(404, f"unknown run {run_id}")
        return run_dir

    return app
