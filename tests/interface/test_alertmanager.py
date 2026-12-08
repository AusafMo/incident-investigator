"""Alertmanager webhook: its own token, firing groups only, one investigation per group, and a concurrency cap."""

import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from incident_investigator.application import service
from incident_investigator.config import Settings
from incident_investigator.domain.incident import Severity
from incident_investigator.infrastructure.catalog import Catalog
from incident_investigator.interface.console.alertmanager import AmPayload, to_incident
from incident_investigator.interface.console.app import build_app

TOKEN = "test-am-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def payload(group: str = "{}:{alertname=\"HighErrorRate\"}", status: str = "firing", **labels) -> dict:
    return {
        "version": "4", "groupKey": group, "status": status, "receiver": "investigator",
        "commonLabels": {"alertname": "HighErrorRate", "severity": "critical", **labels},
        "commonAnnotations": {"summary": "Checkout error rate above 5%"},
        "alerts": [
            {"status": status, "labels": {"alertname": "HighErrorRate", "service": "checkout-api"},
             "annotations": {"summary": "5xx ratio 0.12"}, "startsAt": "2026-03-01T10:04:00Z"},
            {"status": status, "labels": {"alertname": "HighLatency", "service": "payments"},
             "annotations": {"description": "p99 2.4s"}, "startsAt": "2026-03-01T10:02:30Z"},
        ],
    }


@pytest.fixture
def started(monkeypatch):
    """Replace the investigation with a stub that waits until released; record what it was given."""
    calls, release = [], asyncio.Event()

    async def fake(incident, settings, **kw):
        calls.append((incident, kw))
        await release.wait()

    monkeypatch.setattr(service, "investigate_live", fake)
    return calls, release


def client(tmp_path, **overrides) -> httpx.AsyncClient:
    base = dict(_env_file=None, runs_dir=tmp_path / "runs", data_plane="live", llm_api_key="k", llm_model="m",
                alertmanager_token=TOKEN, console_auth_token="console-token")
    app = build_app(Settings(**(base | overrides)))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://console")


def test_payload_becomes_incident():
    catalog = Catalog.model_validate({"services": [{"name": "checkout", "labels": {"metrics": "checkout-api"}}]})
    now = datetime(2026, 3, 1, 10, 6, tzinfo=UTC)
    inc = to_incident(AmPayload.model_validate(payload()), catalog=catalog, now=now)
    assert inc is not None and inc.id.startswith("AM-")
    assert inc.severity is Severity.SEV2
    assert inc.impact_started_at == datetime(2026, 3, 1, 10, 2, 30, tzinfo=UTC)  # earliest firing alert
    assert inc.affected_services == ["checkout", "payments"]  # source label mapped through the catalog
    assert inc.title == "Checkout error rate above 5%"
    assert [a.name for a in inc.alerts] == ["HighErrorRate", "HighLatency"]
    assert to_incident(AmPayload.model_validate(payload(status="resolved")), catalog=catalog) is None


async def test_needs_its_own_token_not_the_console_one(tmp_path, started):
    async with client(tmp_path) as c:
        none = await c.post("/api/alertmanager", json=payload())
        garbage = await c.post("/api/alertmanager", content=b"{not json")
        console = await c.post("/api/alertmanager", json=payload(), headers={"Authorization": "Bearer console-token"})
        other_routes = await c.get("/api/runs", headers=AUTH)  # the webhook token opens nothing else
    assert none.status_code == 401 and console.status_code == 401
    assert garbage.status_code == 401  # the token is checked before the body is parsed
    assert other_routes.status_code == 401
    assert started[0] == []


async def test_disabled_without_token_and_outside_live_mode(tmp_path, started):
    async with client(tmp_path, alertmanager_token=None, console_auth_token=None) as c:
        off = await c.post("/api/alertmanager", json=payload(), headers=AUTH)
    async with client(tmp_path, data_plane="simulated") as c:
        simulated = await c.post("/api/alertmanager", json=payload(), headers=AUTH)
    assert off.status_code == 404 and simulated.status_code == 409


async def test_rejects_a_body_that_is_not_an_alert_group(tmp_path, started):
    async with client(tmp_path) as c:
        bad = await c.post("/api/alertmanager", json={"hello": "world"}, headers=AUTH)
    assert bad.status_code == 422 and started[0] == []


async def test_starts_once_per_group_and_caps_concurrency(tmp_path, started):
    calls, release = started
    async with client(tmp_path, alertmanager_max_concurrent=2) as c:
        first = await c.post("/api/alertmanager", json=payload(group="a"), headers=AUTH)
        again = await c.post("/api/alertmanager", json=payload(group="a"), headers=AUTH)
        second = await c.post("/api/alertmanager", json=payload(group="b"), headers=AUTH)
        third = await c.post("/api/alertmanager", json=payload(group="c"), headers=AUTH)
        resolved = await c.post("/api/alertmanager", json=payload(group="d", status="resolved"), headers=AUTH)
        await asyncio.sleep(0)
        assert len(calls) == 2
        release.set()
        for _ in range(20):
            await asyncio.sleep(0)
        after = await c.post("/api/alertmanager", json=payload(group="c"), headers=AUTH)
    assert first.status_code == 202 and first.json()["run_id"]
    assert again.status_code == 200 and again.json() == {"status": "duplicate", "run_id": first.json()["run_id"]}
    assert second.status_code == 202
    assert third.status_code == 503 and third.headers["retry-after"]  # Alertmanager retries 5xx, not 4xx
    assert resolved.status_code == 200 and resolved.json()["status"] == "ignored"
    assert after.status_code == 202  # slots freed once runs finish
    incident, kw = calls[0]
    assert incident.affected_services == ["checkout-api", "payments"] and kw["meta_extra"] == {"source": "alertmanager"}
