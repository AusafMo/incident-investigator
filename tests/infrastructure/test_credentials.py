"""Live credentials must be read-only: a source whose credential may write, or cannot be checked, is refused."""

import httpx
import pytest

from incident_investigator.config import Settings
from incident_investigator.infrastructure.catalog import Catalog, ServiceEntry
from incident_investigator.infrastructure.connectors import credentials
from incident_investigator.infrastructure.connectors.credentials import enforce_read_only, github_write_access
from incident_investigator.infrastructure.connectors.mcp.grafana import GRAFANA_TOOLS
from incident_investigator.infrastructure.connectors.mcp.kubernetes import KUBERNETES_TOOLS
from incident_investigator.infrastructure.connectors.mcp.session import McpServerConfig
from incident_investigator.infrastructure.connectors.registry import build_data_plane
from incident_investigator.simulation.mcp_fake import grafana_server, kubernetes_server
from incident_investigator.simulation.upstreams import asgi_transports, build_upstreams, repo_map
from incident_investigator.simulation.world import World
from tests.worlds import write_world

CATALOG = Catalog(services=[ServiceEntry(name="payments-api", repo="example/payments-api")])


def settings(**kw) -> Settings:
    return Settings(_env_file=None, llm_api_key=None, data_plane="live", kubeconfig="/nonexistent/kubeconfig", **kw)


async def plane_with(tmp_path, *, permissions=None, github: httpx.MockTransport | None = None):
    world = World.load(write_world(tmp_path / "w"))
    up = build_upstreams(world, timeout_delay=0.2)
    plane = build_data_plane(
        base_urls=up.base_urls, repos=repo_map(world), transports=asgi_transports(up), timeout=0.05,
        store_dir=tmp_path / "s",
        grafana=McpServerConfig(name="grafana", transport="memory", tools=GRAFANA_TOOLS,
                                server=grafana_server(world, permissions=permissions)),
        kubernetes=McpServerConfig(name="kubernetes", transport="memory", tools=KUBERNETES_TOOLS,
                                   server=kubernetes_server(world)))
    if github is not None:
        plane.deploys.http = httpx.AsyncClient(base_url="https://api.github.test", transport=github)
        plane._clients.append(plane.deploys.http)
    await plane.open()
    return plane


@pytest.fixture
def k8s_read_only(monkeypatch):
    monkeypatch.setattr(credentials, "kubernetes_write_access", lambda kubeconfig, namespace: [])


async def test_viewer_grafana_is_kept_and_editor_is_refused(tmp_path, k8s_read_only):
    plane = await plane_with(tmp_path)
    checks = await enforce_read_only(plane, settings(), CATALOG)
    assert {c.source: c.kept for c in checks}["grafana"] and plane.metrics is not None
    await plane.aclose()

    plane = await plane_with(tmp_path / "2", permissions={"dashboards:read": [], "dashboards:write": ["*"]})
    checks = await enforce_read_only(plane, settings(), CATALOG)
    grafana = next(c for c in checks if c.source == "grafana")
    assert not grafana.kept and "dashboards:write" in grafana.reason
    assert plane.metrics is None and plane.logs is None and plane.traces is None
    assert "query_metric" not in plane.data_tools() and "query_metric" in plane.missing_tools()
    await plane.aclose()


async def test_unverifiable_grafana_fails_closed_and_the_override_keeps_it(tmp_path, k8s_read_only, caplog):
    plane = await plane_with(tmp_path, permissions={})
    checks = await enforce_read_only(plane, settings(), CATALOG)
    assert not next(c for c in checks if c.source == "grafana").kept and plane.metrics is None
    await plane.aclose()

    plane = await plane_with(tmp_path / "2", permissions={"datasources:write": ["*"]})
    checks = await enforce_read_only(plane, settings(allow_write_credentials=True), CATALOG)
    grafana = next(c for c in checks if c.source == "grafana")
    assert grafana.kept and not grafana.read_only and plane.metrics is not None
    assert "ALLOW_WRITE_CREDENTIALS=true" in caplog.text
    await plane.aclose()


async def test_kubernetes_identity_that_may_write_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(credentials, "kubernetes_write_access", lambda kubeconfig, namespace: ["delete pods"])
    plane = await plane_with(tmp_path)
    checks = await enforce_read_only(plane, settings(), CATALOG)
    k8s = next(c for c in checks if c.source == "kubernetes")
    assert not k8s.kept and "delete pods" in k8s.reason and plane.kubernetes is None
    assert "describe_object" in plane.missing_tools()
    await plane.aclose()


async def test_kubernetes_check_failure_fails_closed(tmp_path):
    plane = await plane_with(tmp_path)  # the kubeconfig does not exist: the access review cannot run
    checks = await enforce_read_only(plane, settings(), CATALOG)
    assert not next(c for c in checks if c.source == "kubernetes").kept and plane.kubernetes is None
    await plane.aclose()


def test_kubernetes_access_review_uses_self_subject_access_reviews(monkeypatch):
    from kubernetes import client, config

    asked = []

    class FakeApi:
        def __init__(self, _client):
            pass

        def create_self_subject_access_review(self, review):
            attrs = review.spec.resource_attributes
            asked.append((attrs.verb, attrs.resource, attrs.namespace))
            allowed = (attrs.verb, attrs.resource) == ("patch", "deployments")
            return client.V1SelfSubjectAccessReview(spec=review.spec,
                                                    status=client.V1SubjectAccessReviewStatus(allowed=allowed))

    class FakeClient:
        def close(self):
            pass

    monkeypatch.setattr(config, "new_client_from_config", lambda config_file=None: FakeClient())
    monkeypatch.setattr(client, "AuthorizationV1Api", FakeApi)
    assert credentials.kubernetes_write_access(None, "payments") == ["patch deployments"]
    assert ("delete", "pods", "payments") in asked and ("get", "secrets", "payments") in asked


def _github(scopes: str | None, probe_status: int = 403) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rate_limit":
            headers = {"x-oauth-scopes": scopes} if scopes is not None else {}
            return httpx.Response(200, json={}, headers=headers)
        assert request.method == "POST" and request.content == b"{}"  # empty body: nothing can be created
        return httpx.Response(probe_status, json={"message": "..."})
    return httpx.MockTransport(handler)


@pytest.mark.parametrize("scopes,probe,writes", [
    ("", 403, []),                          # classic token without scopes
    ("read:org, read:packages", 403, []),
    ("repo, read:org", 403, ["repo"]),      # classic token that can push
    (None, 403, []),                        # fine-grained, no write permission
    (None, 404, []),
    (None, 422, ["deployments:write on example/payments-api", "contents:write on example/payments-api"]),
])
async def test_github_token_permissions(scopes, probe, writes):
    async with httpx.AsyncClient(base_url="https://api.github.test", transport=_github(scopes, probe)) as http:
        assert await github_write_access(http, ["example/payments-api"]) == writes


async def test_github_unclear_answer_fails_closed(tmp_path, k8s_read_only):
    plane = await plane_with(tmp_path, github=_github(None, 500))
    checks = await enforce_read_only(plane, settings(github_token="ghp_secret_value_for_test"), CATALOG)
    github = next(c for c in checks if c.source == "github")
    assert not github.kept and plane.deploys is None and plane.diffs is None
    assert "ghp_secret_value_for_test" not in github.reason
    await plane.aclose()
