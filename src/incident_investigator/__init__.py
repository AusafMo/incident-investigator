"""Incident Investigator: a self-hostable AI incident investigator.

The public SDK (docs/SDK.md):

    Investigator                  runs investigations (live sources, or a simulated scenario world)
    grafana_mcp, kubernetes_mcp,  live sources: the official Grafana and Kubernetes MCP servers, GitHub,
    github, connector_source      and a custom connector for any data-plane slot
    Connector, ToolResult,        the base class for custom sources and what its methods return
    Evidence, SourceKind,
    Completeness
    Incident, Alert, Severity     the input
    Report                        the output
    BudgetCaps, Catalog,          run budgets, the service catalogue, settings
    ServiceEntry, Settings

Names are imported on first use, so `import incident_investigator` stays cheap.
"""

from importlib import import_module
from typing import TYPE_CHECKING

__version__ = "0.1.0"

_EXPORTS = {
    "Investigator": "incident_investigator.sdk",
    "Source": "incident_investigator.sdk",
    "grafana_mcp": "incident_investigator.sdk",
    "kubernetes_mcp": "incident_investigator.sdk",
    "github": "incident_investigator.sdk",
    "connector_source": "incident_investigator.sdk",
    "load_incident": "incident_investigator.sdk",
    "Connector": "incident_investigator.infrastructure.connectors.base",
    "ToolResult": "incident_investigator.domain.evidence",
    "Evidence": "incident_investigator.domain.evidence",
    "SourceKind": "incident_investigator.domain.evidence",
    "Completeness": "incident_investigator.domain.evidence",
    "Incident": "incident_investigator.domain.incident",
    "Alert": "incident_investigator.domain.incident",
    "Severity": "incident_investigator.domain.incident",
    "Report": "incident_investigator.domain.report",
    "BudgetCaps": "incident_investigator.domain.budget",
    "Catalog": "incident_investigator.infrastructure.catalog",
    "ServiceEntry": "incident_investigator.infrastructure.catalog",
    "Settings": "incident_investigator.config",
}
__all__ = ["__version__", *_EXPORTS]

if TYPE_CHECKING:
    from incident_investigator.config import Settings
    from incident_investigator.domain.budget import BudgetCaps
    from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind, ToolResult
    from incident_investigator.domain.incident import Alert, Incident, Severity
    from incident_investigator.domain.report import Report
    from incident_investigator.infrastructure.catalog import Catalog, ServiceEntry
    from incident_investigator.infrastructure.connectors.base import Connector
    from incident_investigator.sdk import (
        Investigator,
        Source,
        connector_source,
        github,
        grafana_mcp,
        kubernetes_mcp,
        load_incident,
    )


def __getattr__(name: str):
    if name in _EXPORTS:
        return getattr(import_module(_EXPORTS[name]), name)
    raise AttributeError(f"module 'incident_investigator' has no attribute {name!r}")
