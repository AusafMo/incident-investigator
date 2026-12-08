"""Builds the full set of connectors for one investigation run.

Each run gets fresh connectors: its own cache, its own circuit breakers and its own web-search
budget. Pass `transports` to route a source in-process (synthetic upstreams); omit it for real hosts.
Pass `grafana` / `kubernetes` MCP server configs to back metrics, logs, traces and Kubernetes with the official
MCP servers instead (the agent-facing tools stay the same).

A source can also be absent (None): its category, its tools and every prompt mention of them disappear, so an
agent is never offered a tool with no backend.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from purgatory import AsyncCircuitBreakerFactory

from incident_investigator.config import LlmMode
from incident_investigator.infrastructure.connectors.base import Connector, EventHook, _no_events
from incident_investigator.infrastructure.connectors.change.flags import FlagsConnector
from incident_investigator.infrastructure.connectors.change.github import (
    GitHubCompareConnector,
    GitHubDeploymentsConnector,
)
from incident_investigator.infrastructure.connectors.external.web import WebSearchConnector
from incident_investigator.infrastructure.connectors.infrastructure.kubernetes import KubernetesConnector
from incident_investigator.infrastructure.connectors.knowledge.context import (
    ContextConnector,
    KnowledgeContextConnector,
)
from incident_investigator.infrastructure.connectors.mcp.grafana import (
    GRAFANA_TOOLS,
    GrafanaLogsConnector,
    GrafanaMetricsConnector,
    GrafanaOptions,
    GrafanaTracesConnector,
    _Datasources,
)
from incident_investigator.infrastructure.connectors.mcp.kubernetes import KUBERNETES_TOOLS, KubernetesMcpConnector
from incident_investigator.infrastructure.connectors.mcp.session import McpServerConfig, McpSource
from incident_investigator.infrastructure.connectors.knowledge.incidents import (
    IncidentHistoryConnector,
    KnowledgeHistoryConnector,
)
from incident_investigator.infrastructure.connectors.observability.loki import LokiConnector
from incident_investigator.infrastructure.connectors.observability.prometheus import PrometheusConnector
from incident_investigator.infrastructure.connectors.observability.traces import TracesConnector
from incident_investigator.infrastructure.connectors.work.issues import IssuesConnector


# Agent-facing data tools per connector category. A category without a connector offers none of them.
CATEGORY_TOOLS: dict[str, tuple[str, ...]] = {
    "observability/metrics": ("list_metrics", "query_metric", "scan_metrics"),
    "observability/logs": ("query_logs", "scan_errors"),
    "observability/traces": ("search_traces",),
    "change/deploys": ("list_deployments",),
    "change/config": ("compare_versions",),
    "change/flags": ("flag_history",),
    "work/issues": ("search_tickets",),
    "knowledge/context": ("get_topology", "get_baselines", "find_services"),
    "knowledge/incidents": ("similar_incidents",),
    "infrastructure/kubernetes": ("describe_object", "object_changes"),
    "external/web": ("search_error",),
}


@dataclass
class DataPlane:
    metrics: PrometheusConnector | None
    logs: LokiConnector | None
    traces: TracesConnector | None
    deploys: GitHubDeploymentsConnector | None
    diffs: GitHubCompareConnector | None
    flags: FlagsConnector | None
    tickets: IssuesConnector | None
    context: ContextConnector | None
    history: IncidentHistoryConnector | None
    web: WebSearchConnector | None
    kubernetes: KubernetesConnector | None
    _clients: list[httpx.AsyncClient] = field(default_factory=list)
    _mcp: list[McpSource] = field(default_factory=list)

    def connectors(self) -> list[Connector]:
        return [c for c in (self.metrics, self.logs, self.traces, self.deploys, self.diffs, self.flags, self.tickets,
                            self.context, self.history, self.web, self.kubernetes) if c is not None]

    def categories(self) -> set[str]:
        return {c.category for c in self.connectors()}

    def data_tools(self) -> set[str]:
        """Names of the data tools this plane can back."""
        tools = {t for cat in self.categories() for t in CATEGORY_TOOLS.get(cat, ())}
        if self.context is not None and not hasattr(self.context, "find_services"):
            tools.discard("find_services")
        return tools

    def missing_tools(self) -> frozenset[str]:
        """Data tools of categories this plane has no connector for: hidden from agents, prompts and the
        missing-evidence check."""
        have = self.categories()
        return frozenset(t for cat, tools in CATEGORY_TOOLS.items() if cat not in have for t in tools)

    async def open(self) -> None:
        """Connect MCP servers up front, in the task that will close them. A server that cannot be reached is
        left closed; its tools then return UNAVAILABLE errors (and retry the connection) instead of failing the run."""
        for source in self._mcp:
            try:
                await source.open()
            except Exception:  # noqa: BLE001 - reported through tool results
                pass

    async def aclose(self) -> None:
        for client in self._clients:
            await client.aclose()
        for source in reversed(self._mcp):  # in-process sessions nest: close the last opened first
            await source.aclose()


def build_data_plane(
    *,
    base_urls: dict[str, str],
    repos: dict[str, str],
    transports: dict[str, Any] | None = None,
    timeout: float = 2.0,
    attempts: int = 3,
    breaker_threshold: int = 3,
    breaker_ttl: float = 30.0,
    web_mcp_url: str | None = None,
    web_searches: int = 2,
    mode: LlmMode = "live",
    store_dir: Path = Path("runs/llm-cache"),
    on_event: EventHook = _no_events,
    kb=None,
    grafana: McpServerConfig | None = None,
    grafana_options: GrafanaOptions | None = None,
    kubernetes: McpServerConfig | None = None,
    kubernetes_namespace: str = "default",
    catalog=None,
) -> DataPlane:
    """With `kb`, system context and incident history come from the knowledge base instead of fixtures."""
    transports = transports or {}
    breakers = AsyncCircuitBreakerFactory(default_threshold=breaker_threshold, default_ttl=breaker_ttl)
    clients: list[httpx.AsyncClient] = []

    def client(name: str) -> httpx.AsyncClient:
        c = httpx.AsyncClient(base_url=base_urls[name], transport=transports.get(name), timeout=timeout)
        clients.append(c)
        return c

    common = {"breakers": breakers, "attempts": attempts, "on_event": on_event}
    fixtures = client("fixtures")
    github = client("github")
    plane = DataPlane(
        metrics=PrometheusConnector(client("prometheus"), **common),
        logs=LokiConnector(client("loki"), **common),
        traces=TracesConnector(fixtures, **common),
        deploys=GitHubDeploymentsConnector(github, repos=repos, **common),
        diffs=GitHubCompareConnector(github, repos=repos, **common),
        flags=FlagsConnector(fixtures, **common),
        tickets=IssuesConnector(fixtures, **common),
        context=KnowledgeContextConnector(fixtures, kb=kb, **common) if kb else ContextConnector(fixtures, **common),
        history=KnowledgeHistoryConnector(fixtures, kb=kb, **common) if kb else IncidentHistoryConnector(fixtures, **common),
        web=WebSearchConnector(fixtures, mcp_url=web_mcp_url, max_searches=web_searches, mode=mode,
                               store_dir=store_dir, **common),
        kubernetes=KubernetesConnector(fixtures, **common),
        _clients=clients,
    )
    attach_mcp(plane, common, grafana=grafana, grafana_options=grafana_options, kubernetes=kubernetes,
               kubernetes_namespace=kubernetes_namespace, catalog=catalog)
    return plane


def attach_mcp(plane: DataPlane, common: dict[str, Any], *, grafana: McpServerConfig | None,
               grafana_options: GrafanaOptions | None, kubernetes: McpServerConfig | None,
               kubernetes_namespace: str = "default", catalog=None) -> None:
    """Back metrics, logs and traces with the Grafana MCP server, and Kubernetes with the Kubernetes MCP server.
    Every MCP tool call is limited to the read-only tools the connectors use."""
    from incident_investigator.infrastructure.catalog import EMPTY

    catalog = catalog or EMPTY
    if grafana is not None:
        source = McpSource(McpServerConfig(**{**grafana.__dict__, "tools": grafana.tools & GRAFANA_TOOLS}))
        options = grafana_options or GrafanaOptions()
        ds = _Datasources(source, options)
        kw = {"datasources": ds, "options": options, "catalog": catalog, **common}
        plane.metrics = GrafanaMetricsConnector(source, **kw)
        plane.logs = GrafanaLogsConnector(source, **kw)
        plane.traces = GrafanaTracesConnector(source, **kw)
        plane._mcp.append(source)
    if kubernetes is not None:
        source = McpSource(McpServerConfig(**{**kubernetes.__dict__, "tools": kubernetes.tools & KUBERNETES_TOOLS}))
        plane.kubernetes = KubernetesMcpConnector(source, namespace=kubernetes_namespace, catalog=catalog, **common)
        plane._mcp.append(source)
