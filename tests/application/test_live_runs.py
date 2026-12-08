"""Whole investigations on the MCP path: a simulated run through the MCP fakes, and a live-mode run (no scenario
world) whose output files must not contain any configured secret."""

from incident_investigator.application.service import investigate, investigate_live
from incident_investigator.config import Settings
from incident_investigator.domain.taxonomy import Verdict
from incident_investigator.infrastructure.catalog import Catalog, ServiceEntry
from incident_investigator.infrastructure.connectors.live import build_live_data_plane
from incident_investigator.infrastructure.connectors.mcp.grafana import GRAFANA_TOOLS
from incident_investigator.infrastructure.connectors.mcp.session import McpServerConfig
from incident_investigator.infrastructure.connectors.registry import attach_mcp
from incident_investigator.simulation.mcp_fake import grafana_server
from incident_investigator.simulation.upstreams import build_upstreams
from incident_investigator.simulation.world import World
from tests.application.harness import offline_settings
from tests.application.test_orchestrator import factory, multi_routes
from tests.worlds import write_world

SECRETS = {"llm_api_key": "sk-test-llm-key-0001", "grafana_mcp_token": "mcp-caller-token-0002",
           "grafana_service_account_token": "glsa_test_token_0003", "github_token": "github_pat_test_0004",
           "alertmanager_token": "am-webhook-token-0005", "firecrawl_api_key": "fc-test-key-0006"}


async def test_simulated_run_through_the_mcp_fakes(tmp_path):
    settings = offline_settings(tmp_path).model_copy(update={"simulated_via_mcp": True})
    result = await investigate(write_world(tmp_path / "w"), settings, system="multi-agent", client_factory=factory(multi_routes()),
                               connector_timeout=0.05)
    assert result.report.verdict == Verdict.CONCLUSIVE
    connectors = {e.payload.get("connector") for e in result.ctx.bus.events if e.type == "tool_called"}
    assert "mcp-grafana/prometheus" in connectors and "prometheus" not in connectors


async def test_live_run_uses_configured_sources_and_never_writes_secrets(tmp_path):
    scenario = write_world(tmp_path / "w")
    world = World.load(scenario)
    upstreams = build_upstreams(world, timeout_delay=0.2)
    catalog = Catalog(services=[ServiceEntry(name=s.name, owner=s.owner, repo=s.repo, depends_on=s.depends_on)
                                for s in world.context.services])
    settings = Settings(_env_file=None, llm_mode="live", runs_dir=tmp_path / "runs", llm_cache_dir=tmp_path / "cache",
                        data_plane="live", github_api_url="http://github.sim", **SECRETS)

    def plane_factory(s, *, catalog, kb, work_dir, on_event):
        # The GitHub token is checked by the read-only gate; the simulated GitHub answers like a read-only token.
        import httpx

        def github(request: httpx.Request):
            if request.url.path == "/rate_limit":
                return httpx.Response(200, json={}, headers={"x-oauth-scopes": "read:org"})
            return None

        sim = httpx.ASGITransport(app=upstreams.apps["github"])

        class Transport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                return github(request) or await sim.handle_async_request(request)

        plane = build_live_data_plane(s, catalog=catalog, kb=kb, work_dir=work_dir, on_event=on_event,
                                      github_transport=Transport())
        attach_mcp(plane, {"breakers": plane.deploys.breakers, "attempts": 3, "on_event": on_event},
                   grafana=McpServerConfig(name="grafana", transport="memory", tools=GRAFANA_TOOLS,
                                           server=grafana_server(world)), grafana_options=None, kubernetes=None,
                   catalog=catalog)
        return plane

    result = await investigate_live(world.incident, settings, system="multi-agent", client_factory=factory(multi_routes()),
                                    catalog=catalog, plane_factory=plane_factory)
    assert result.report.verdict == Verdict.CONCLUSIVE
    plane = result.ctx.data
    assert plane.flags is None and plane.tickets is None and plane.kubernetes is None
    assert {"flag_history", "search_tickets", "object_changes"} <= plane.missing_tools()
    assert {"query_metric", "list_deployments", "search_error"} <= plane.data_tools()
    files = [p for p in result.run_dir.rglob("*") if p.is_file()]
    assert any(p.name == "sources.json" for p in files)
    for path in files:
        text = path.read_text(errors="replace")
        for name, secret in SECRETS.items():
            assert secret not in text, f"{name} leaked into {path.relative_to(result.run_dir)}"
