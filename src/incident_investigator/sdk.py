"""Investigate incidents from Python. See docs/SDK.md.

    from incident_investigator import Investigator, grafana_mcp, github

    investigator = Investigator(model="...", api_key="...", sources=[grafana_mcp(url="..."), github(token="...")],
                                catalog="services.yaml")
    report = await investigator.investigate(incident)                  # live sources, read-only
    report = await investigator.investigate_scenario("data/scenarios/sc-01")   # a simulated world, no infrastructure

Every investigation runs the same code as the CLI, the console and the workers (application.service): the run is
written under `runs_dir` (events, report, state), and the default system is single-verified. Unset arguments come
from the environment and `.env`, as everywhere else (config.Settings).
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import SecretStr
from purgatory import AsyncCircuitBreakerFactory

from incident_investigator.application.agents.runtime import ClientFactory
from incident_investigator.application.service import RunResult, investigate, investigate_live, load_catalog
from incident_investigator.application.systems import DEFAULT_SYSTEM
from incident_investigator.config import Settings
from incident_investigator.domain.budget import BudgetCaps
from incident_investigator.domain.incident import Incident
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.catalog import Catalog
from incident_investigator.infrastructure.connectors.base import Connector
from incident_investigator.infrastructure.connectors.live import build_live_data_plane

# Data-plane slots, each with the category its connector must declare. A slot's tools (registry.CATEGORY_TOOLS) call
# the methods of the built-in connector for that slot; a custom connector implements the same methods.
SLOTS: dict[str, str] = {
    "metrics": "observability/metrics", "logs": "observability/logs", "traces": "observability/traces",
    "deploys": "change/deploys", "diffs": "change/config", "flags": "change/flags", "tickets": "work/issues",
    "context": "knowledge/context", "history": "knowledge/incidents", "web": "external/web",
    "kubernetes": "infrastructure/kubernetes",
}
_SECRETS = frozenset({"llm_api_key", "grafana_mcp_token", "grafana_service_account_token", "github_token",
                      "firecrawl_api_key"})

# Builds a custom connector for one run: called as factory(http=None, breakers=..., attempts=..., on_event=...), the
# keywords of Connector.__init__, so a Connector subclass is itself a factory.
ConnectorFactory = Callable[..., Connector]


@dataclass(frozen=True)
class Source:
    """One live data source: settings for a built-in source, or a custom connector for one slot."""

    name: str
    settings: Mapping[str, Any] = field(default_factory=dict)
    slot: str | None = None
    connector: ConnectorFactory | None = None


def grafana_mcp(url: str | None = None, *, token: str | None = None, command: str | None = None,
                grafana_url: str | None = None, service_account_token: str | None = None,
                sources: str = "metrics,logs,traces", prometheus_uid: str | None = None, loki_uid: str | None = None,
                tempo_uid: str | None = None) -> Source:
    """Metrics, logs and traces through the official Grafana MCP server: the URL of a running server (with its
    caller token), or a command that starts it over stdio (read-only flags are added). docs/CONNECTORS.md."""
    if not (url or command):
        raise ValueError("grafana_mcp needs the server's url or a command that starts it")
    return Source("grafana", {"grafana_mcp_url": url, "grafana_mcp_token": token, "grafana_mcp_command": command,
                              "grafana_url": grafana_url, "grafana_service_account_token": service_account_token,
                              "grafana_sources": sources, "grafana_prometheus_uid": prometheus_uid,
                              "grafana_loki_uid": loki_uid, "grafana_tempo_uid": tempo_uid})


def kubernetes_mcp(url: str | None = None, *, command: str | None = None, kubeconfig: str | Path | None = None,
                   namespace: str = "default") -> Source:
    """Kubernetes objects and changes through the official Kubernetes MCP server (URL, or a stdio command that this
    package configures read-only). The kubeconfig's identity is checked for write access before use."""
    if not (url or command):
        raise ValueError("kubernetes_mcp needs the server's url or a command that starts it")
    return Source("kubernetes", {"kubernetes_mcp_url": url, "kubernetes_mcp_command": command,
                                 "kubeconfig": Path(kubeconfig) if kubeconfig else None,
                                 "kubernetes_namespace": namespace})


def github(token: str | None = None, *, api_url: str = "https://api.github.com") -> Source:
    """Deployments and diffs from GitHub, for the repos named in the service catalogue. Use a read-only token."""
    return Source("github", {"github_token": token, "github_api_url": api_url})


def connector_source(slot: str, factory: ConnectorFactory) -> Source:
    """A custom connector for one data-plane slot, replacing (or adding) that source. See docs/SDK.md."""
    if slot not in SLOTS:
        raise ValueError(f"unknown slot {slot!r}; choose one of {', '.join(SLOTS)}")
    return Source(f"custom:{slot}", slot=slot, connector=factory)


def _secret(name: str, value: Any) -> Any:
    return SecretStr(value) if name in _SECRETS and isinstance(value, str) else value


def load_incident(value: "Incident | Mapping[str, Any] | str | Path", *, catalog: Catalog | None = None) -> Incident:
    """An incident from an Incident, its JSON (a dict or a file), or an Alertmanager webhook payload."""
    if isinstance(value, Incident):
        return value
    data = json.loads(Path(value).read_text()) if isinstance(value, (str, Path)) else dict(value)
    if "groupKey" in data and "alerts" in data:  # an Alertmanager webhook payload
        from incident_investigator.interface.console.alertmanager import AmPayload, to_incident

        incident = to_incident(AmPayload.model_validate(data), catalog=catalog or Catalog())
        if incident is None:
            raise ValueError("nothing in this Alertmanager payload is firing")
        return incident
    return Incident.model_validate(data)


class Investigator:
    """Runs investigations. Arguments left unset come from the environment and `.env` (LLM_MODEL, LLM_API_KEY, ...).

    model, api_key, base_url   any OpenAI-compatible chat-completions endpoint
    sources                    live sources (grafana_mcp, kubernetes_mcp, github, connector_source); with none, the
                               live sources configured in the environment are used
    catalog                    the service catalogue (a Catalog or a services.yaml path): repos, owners, labels
    system                     single-verified (default) or single-agent; the experiments need their extra
    caps                       per-run budgets (tool calls, tokens, wall time, verification rounds)
    client_factory             builds the chat client for each agent role (tests pass a scripted client)
    """

    def __init__(self, *, model: str | None = None, api_key: str | None = None, base_url: str | None = None,
                 sources: Sequence[Source] = (), catalog: Catalog | str | Path | None = None,
                 system: str = DEFAULT_SYSTEM, caps: BudgetCaps | None = None, runs_dir: str | Path | None = None,
                 settings: Settings | None = None, client_factory: ClientFactory | None = None) -> None:
        overrides: dict[str, Any] = {"llm_model": model, "llm_api_key": api_key, "llm_base_url": base_url,
                                     "runs_dir": Path(runs_dir) if runs_dir is not None else None}
        for source in sources:
            overrides.update(source.settings)
        base = settings if settings is not None else Settings()
        self.settings = base.model_copy(update={k: _secret(k, v) for k, v in overrides.items() if v is not None})
        self.sources = list(sources)
        self.catalog = Catalog.load(Path(catalog)) if isinstance(catalog, (str, Path)) else catalog
        self.system = system
        self.caps = caps
        self.client_factory = client_factory

    async def run(self, incident: "Incident | Mapping[str, Any] | str | Path", **kwargs: Any) -> RunResult:
        """Investigate against the live sources; returns the run (report, run directory, final state)."""
        catalog = self.catalog if self.catalog is not None else load_catalog(self.settings)
        return await investigate_live(load_incident(incident, catalog=catalog), self.settings, system=self.system,
                                      client_factory=self.client_factory, caps=self.caps, catalog=catalog,
                                      plane_factory=self._plane_factory(), **kwargs)

    async def investigate(self, incident: "Incident | Mapping[str, Any] | str | Path", **kwargs: Any) -> Report:
        """Investigate an incident (or an Alertmanager payload) against the live sources and return the report."""
        return (await self.run(incident, **kwargs)).report

    async def run_scenario(self, scenario: str | Path, **kwargs: Any) -> RunResult:
        """Investigate a simulated scenario world: a bundled demo world (dev-01..03), a name under data/scenarios, or
        a path. No infrastructure needed."""
        from incident_investigator.simulation import scenarios

        return await investigate(scenarios.find(str(scenario)) or Path(scenario), self.settings, system=self.system,
                                 client_factory=self.client_factory, caps=self.caps, **kwargs)

    async def investigate_scenario(self, scenario: str | Path, **kwargs: Any) -> Report:
        return (await self.run_scenario(scenario, **kwargs)).report

    def _plane_factory(self) -> Callable[..., Any] | None:
        custom = [s for s in self.sources if s.connector is not None]
        if not custom:
            return None

        def build(settings: Settings, *, catalog: Catalog, kb, work_dir: Path, on_event):
            plane = build_live_data_plane(settings, catalog=catalog, kb=kb, work_dir=work_dir, on_event=on_event)
            breakers = AsyncCircuitBreakerFactory(default_threshold=3, default_ttl=30.0)
            for source in custom:
                connector = source.connector(http=None, breakers=breakers, attempts=3, on_event=on_event)
                if connector.category != SLOTS[source.slot]:
                    raise ValueError(f"{type(connector).__name__} declares category {connector.category!r}; the "
                                     f"{source.slot} slot needs {SLOTS[source.slot]!r}")
                connector.clock, connector.ingest_delay = (lambda: datetime.now(UTC)), settings.ingest_delay_seconds
                setattr(plane, source.slot, connector)
            return plane
        return build
