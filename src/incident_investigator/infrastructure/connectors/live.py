"""The data plane for real systems: only the sources that are configured, each read-only.

    metrics, logs, traces   official Grafana MCP server (grafana/mcp-grafana)
    kubernetes              official Kubernetes MCP server (containers/kubernetes-mcp-server)
    deployments, diffs      GitHub REST API (native client; the GitHub MCP server has no deployments or compare)
    context, history        the knowledge base, seeded from the service catalogue
    web search              Firecrawl MCP server, when a key is set
    feature flags, tickets  no live backend: left out

Read-only enforcement for each MCP server, in layers:
  * a server this app launches (stdio) always gets its read-only flags or config from this module;
  * a server reached by URL must be started read-only by its operator (deploy/compose.stack.yaml does);
  * the client only ever calls an allowlist of read-only tools, whatever the server offers;
  * the credentials should be read-only too (Grafana Viewer service account, Kubernetes get/list RBAC).
"""

import shlex
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
from purgatory import AsyncCircuitBreakerFactory

from incident_investigator.config import Settings
from incident_investigator.infrastructure.catalog import Catalog
from incident_investigator.infrastructure.connectors.base import EventHook, _no_events
from incident_investigator.infrastructure.connectors.change.github import (
    GitHubCompareConnector,
    GitHubDeploymentsConnector,
)
from incident_investigator.infrastructure.connectors.external.web import WebSearchConnector
from incident_investigator.infrastructure.connectors.knowledge.context import KnowledgeContextConnector
from incident_investigator.infrastructure.connectors.knowledge.incidents import KnowledgeHistoryConnector
from incident_investigator.infrastructure.connectors.mcp.grafana import GRAFANA_TOOLS, GrafanaOptions
from incident_investigator.infrastructure.connectors.mcp.kubernetes import KUBERNETES_TOOLS
from incident_investigator.infrastructure.connectors.mcp.session import McpServerConfig
from incident_investigator.infrastructure.connectors.registry import DataPlane, attach_mcp

# Appended to a stdio-launched mcp-grafana: no write tools, only the tool groups the connectors use, no usage
# reporting.
GRAFANA_READ_ONLY_ARGS = ("-t", "stdio", "--disable-write", "--enabled-tools", "prometheus,loki,tempo,datasource,api",
                          "--usage-stats=disabled")

KUBERNETES_CONFIG = """# Written by the investigator for a stdio-launched kubernetes-mcp-server. Read-only, core tools only.
read_only = true
toolsets = ["core"]
list_output = "yaml"
{kubeconfig}
[[denied_resources]]
group = ""
version = "v1"
kind = "Secret"
"""


def grafana_config(settings: Settings) -> McpServerConfig | None:
    timeout = settings.mcp_timeout
    if settings.grafana_mcp_url:
        headers = ({"Authorization": f"Bearer {settings.grafana_mcp_token.get_secret_value()}"}
                   if settings.grafana_mcp_token else None)
        return McpServerConfig(name="grafana", transport="streamable-http", tools=GRAFANA_TOOLS,
                               url=settings.grafana_mcp_url, headers=headers, timeout=timeout)
    if settings.grafana_mcp_command:
        command, *args = shlex.split(settings.grafana_mcp_command)
        env = {}
        if settings.grafana_url:
            env["GRAFANA_URL"] = settings.grafana_url
        if settings.grafana_service_account_token:
            env["GRAFANA_SERVICE_ACCOUNT_TOKEN"] = settings.grafana_service_account_token.get_secret_value()
        return McpServerConfig(name="grafana", transport="stdio", tools=GRAFANA_TOOLS, command=command,
                               args=(*args, *GRAFANA_READ_ONLY_ARGS), env=env or None, timeout=timeout)
    return None


def kubernetes_config(settings: Settings, work_dir: Path) -> McpServerConfig | None:
    if settings.kubernetes_mcp_url:
        return McpServerConfig(name="kubernetes", transport="streamable-http", tools=KUBERNETES_TOOLS,
                               url=settings.kubernetes_mcp_url, timeout=settings.mcp_timeout)
    if settings.kubernetes_mcp_command:
        work_dir.mkdir(parents=True, exist_ok=True)
        config = work_dir / "kubernetes-mcp.toml"
        kube = f'kubeconfig = "{settings.kubeconfig.expanduser().resolve()}"\n' if settings.kubeconfig else ""
        config.write_text(KUBERNETES_CONFIG.format(kubeconfig=kube))
        command, *args = shlex.split(settings.kubernetes_mcp_command)
        return McpServerConfig(name="kubernetes", transport="stdio", tools=KUBERNETES_TOOLS, command=command,
                               args=(*args, "--config", str(config)), timeout=settings.mcp_timeout)
    return None


def grafana_options(settings: Settings) -> GrafanaOptions:
    return GrafanaOptions(prometheus_uid=settings.grafana_prometheus_uid, loki_uid=settings.grafana_loki_uid,
                          tempo_uid=settings.grafana_tempo_uid, service_label=settings.service_label,
                          level_label=settings.log_level_label,
                          trace_service_attribute=settings.trace_service_attribute,
                          max_log_lines=settings.max_log_lines)


def build_live_data_plane(settings: Settings, *, catalog: Catalog, kb, work_dir: Path,
                          on_event: EventHook = _no_events, timeout: float = 10.0, attempts: int = 3,
                          breaker_threshold: int = 3, breaker_ttl: float = 30.0,
                          github_transport: httpx.AsyncBaseTransport | None = None,
                          clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> DataPlane:
    breakers = AsyncCircuitBreakerFactory(default_threshold=breaker_threshold, default_ttl=breaker_ttl)
    common = {"breakers": breakers, "attempts": attempts, "on_event": on_event}
    clients: list[httpx.AsyncClient] = []

    deploys = diffs = None
    repos = catalog.repos()
    if repos:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token.get_secret_value()}"
        github = httpx.AsyncClient(base_url=settings.github_api_url, headers=headers, timeout=timeout,
                                   transport=github_transport)
        clients.append(github)
        deploys = GitHubDeploymentsConnector(github, repos=repos, **common)
        diffs = GitHubCompareConnector(github, repos=repos, **common)

    web = None
    if settings.web_search_enabled:
        mcp_url = settings.firecrawl_mcp_url.format(api_key=settings.firecrawl_api_key.get_secret_value())
        web = WebSearchConnector(None, mcp_url=mcp_url, max_searches=settings.web_searches_per_run,
                                 mode=settings.llm_mode, store_dir=settings.llm_cache_dir / "web", **common)

    plane = DataPlane(metrics=None, logs=None, traces=None, deploys=deploys, diffs=diffs, flags=None, tickets=None,
                      context=KnowledgeContextConnector(None, kb=kb, **common),
                      history=KnowledgeHistoryConnector(None, kb=kb, **common),
                      web=web, kubernetes=None, _clients=clients)
    attach_mcp(plane, common, grafana=grafana_config(settings), grafana_options=grafana_options(settings),
               kubernetes=kubernetes_config(settings, work_dir), kubernetes_namespace=settings.kubernetes_namespace,
               catalog=catalog)
    wanted = {s.strip() for s in settings.grafana_sources.split(",")}
    if plane.metrics is not None:
        plane.metrics = plane.metrics if "metrics" in wanted else None
        plane.logs = plane.logs if "logs" in wanted else None
        plane.traces = plane.traces if "traces" in wanted else None
    # Windows reaching the present are settled to now - INGEST_DELAY_SECONDS before a call is recorded, so the
    # critic's re-run of the same args returns the same data (Connector.settle).
    for connector in plane.connectors():
        connector.clock, connector.ingest_delay = clock, settings.ingest_delay_seconds
    return plane


def simulated_mcp_configs(world, settings: Settings) -> dict:
    """Fake MCP servers over a scenario world, for simulated runs with SIMULATED_VIA_MCP=true."""
    from incident_investigator.simulation.mcp_fake import grafana_server, kubernetes_server

    return {"grafana": McpServerConfig(name="grafana", transport="memory", tools=GRAFANA_TOOLS,
                                       server=grafana_server(world, max_log_lines=settings.max_log_lines)),
            "grafana_options": GrafanaOptions(max_log_lines=settings.max_log_lines),
            "kubernetes": McpServerConfig(name="kubernetes", transport="memory", tools=KUBERNETES_TOOLS,
                                          server=kubernetes_server(world))}
