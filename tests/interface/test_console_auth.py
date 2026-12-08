"""Console access control: off by default; when set, everything but /api/status needs credentials."""

import base64

import httpx
import pytest

from incident_investigator.config import Settings
from incident_investigator.interface.cli import build_parser
from incident_investigator.interface.console.app import build_app
from tests.interface.test_console import make_run

PROTECTED = ("/", "/api/runs", "/api/scenarios", "/api/runs/r1/events", "/api/runs/r1/stream", "/static/core.js")


def basic(user: str, password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def client_for(tmp_path, **auth) -> httpx.AsyncClient:
    make_run(tmp_path / "runs")
    app = build_app(Settings(_env_file=None, runs_dir=tmp_path / "runs", **auth))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://console")


async def test_open_when_unset(tmp_path):
    async with client_for(tmp_path) as client:
        responses = [await client.get(path) for path in PROTECTED]
    assert all(r.status_code == 200 for r in responses)


@pytest.mark.parametrize("auth", [{"console_auth_token": "test-token"},
                                  {"console_auth_username": "ops", "console_auth_password": "test-password"}])
async def test_everything_but_status_needs_credentials(tmp_path, auth):
    async with client_for(tmp_path, **auth) as client:
        denied = [await client.get(path) for path in PROTECTED]
        status = await client.get("/api/status")
    assert all(r.status_code == 401 for r in denied)
    assert all(r.headers["www-authenticate"].startswith("Basic ") for r in denied)  # browsers prompt
    assert status.status_code == 200 and "live" in status.json()


@pytest.mark.parametrize("headers", [{"Authorization": "Bearer test-token"}, basic("anyone", "test-token")])
async def test_token_as_bearer_or_basic_password(tmp_path, headers):
    async with client_for(tmp_path, console_auth_token="test-token") as client:
        responses = [await client.get(path, headers=headers) for path in PROTECTED]
    assert all(r.status_code == 200 for r in responses)
    assert "event: end" in responses[PROTECTED.index("/api/runs/r1/stream")].text


async def test_username_and_password(tmp_path):
    async with client_for(tmp_path, console_auth_username="ops", console_auth_password="test-password") as client:
        ok = await client.get("/api/runs", headers=basic("ops", "test-password"))
        wrong_user = await client.get("/api/runs", headers=basic("root", "test-password"))
        bearer = await client.get("/api/runs", headers={"Authorization": "Bearer test-password"})
    assert ok.status_code == 200
    assert wrong_user.status_code == 401 and bearer.status_code == 401


@pytest.mark.parametrize("headers", [{"Authorization": "Bearer wrong"}, basic("anyone", "wrong"),
                                     {"Authorization": "Basic not-base64!"}, {"Authorization": "Token test-token"}])
async def test_bad_credentials_rejected(tmp_path, headers):
    async with client_for(tmp_path, console_auth_token="test-token") as client:
        response = await client.get("/api/runs", headers=headers)
    assert response.status_code == 401


def test_password_alone_configures_nothing():
    # A password alone configures nothing (no username to match), so the console stays open rather than
    # accepting any username with that password.
    from incident_investigator.interface.console.auth import auth_configured

    assert not auth_configured(Settings(_env_file=None, console_auth_password="test-password"))
    assert auth_configured(Settings(_env_file=None, console_auth_token="test-token"))


def test_console_binds_loopback_unless_told_otherwise():
    parser = build_parser()
    assert parser.parse_args(["console"]).host == "127.0.0.1"
    assert parser.parse_args(["console", "--host", "0.0.0.0"]).host == "0.0.0.0"
    assert parser.parse_args(["up", "--host", "0.0.0.0"]).host == "0.0.0.0"
