"""P0 spike: FastAPI's native server-sent events stream run events to the console."""

import json

import httpx
from fastapi import FastAPI
from fastapi.sse import EventSourceResponse, ServerSentEvent

EVENTS = [{"type": "run_started"}, {"type": "agent_activated", "agent": "orchestrator"}, {"type": "run_terminated"}]


def build_app() -> FastAPI:
    app = FastAPI()

    @app.get("/runs/{run_id}/events", response_class=EventSourceResponse)
    async def stream(run_id: str):
        for seq, event in enumerate(EVENTS):
            yield ServerSentEvent(data=event, event=event["type"], id=str(seq))

    return app


async def test_events_stream_as_sse():
    transport = httpx.ASGITransport(app=build_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://console") as client:
        response = await client.get("/runs/r1/events")
    assert response.headers["content-type"].startswith("text/event-stream")
    data = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
    assert [e["type"] for e in data] == ["run_started", "agent_activated", "run_terminated"]
