"""Builds the full set of connectors for one investigation run.

Each run gets fresh connectors: its own cache, its own circuit breakers and its own web-search
budget. Pass `transports` to route a source in-process (synthetic upstreams); omit it for real hosts.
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
from incident_investigator.infrastructure.connectors.knowledge.incidents import (
    IncidentHistoryConnector,
    KnowledgeHistoryConnector,
)
from incident_investigator.infrastructure.connectors.observability.loki import LokiConnector
from incident_investigator.infrastructure.connectors.observability.prometheus import PrometheusConnector
from incident_investigator.infrastructure.connectors.observability.traces import TracesConnector
from incident_investigator.infrastructure.connectors.work.issues import IssuesConnector


@dataclass
class DataPlane:
    metrics: PrometheusConnector
    logs: LokiConnector
    traces: TracesConnector
    deploys: GitHubDeploymentsConnector
    diffs: GitHubCompareConnector
    flags: FlagsConnector
    tickets: IssuesConnector
    context: ContextConnector
    history: IncidentHistoryConnector
    web: WebSearchConnector
    kubernetes: KubernetesConnector
    _clients: list[httpx.AsyncClient] = field(default_factory=list)

    def connectors(self) -> list[Connector]:
        return [self.metrics, self.logs, self.traces, self.deploys, self.diffs, self.flags, self.tickets,
                self.context, self.history, self.web, self.kubernetes]

    async def aclose(self) -> None:
        for client in self._clients:
            await client.aclose()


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
    return DataPlane(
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
