"""The service catalogue (`services.yaml`): services, owners, repos, dependencies and label mappings.

In a real deployment this is the source of system context (topology, owners, SLOs, runbooks) and the map
from a catalogue service name to the value each telemetry source uses for it, e.g. the `service` label in
Prometheus, `service_name` in Loki, `resource.service.name` in Tempo or the Deployment name in Kubernetes.
A missing mapping means the source uses the catalogue name itself.
"""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

Source = Literal["metrics", "logs", "traces", "kubernetes"]


class ServiceEntry(BaseModel):
    name: str
    owner: str = "unknown"
    tier: int = 2
    repo: str | None = Field(default=None, description="owner/repo on GitHub")
    depends_on: list[str] = Field(default_factory=list)
    namespace: str | None = Field(default=None, description="Kubernetes namespace")
    # source -> the value that source uses for this service
    labels: dict[Source, str] = Field(default_factory=dict)
    slo: str | None = None
    runbook: str | None = None
    baselines: dict[str, float] = Field(default_factory=dict)


class Catalog(BaseModel):
    services: list[ServiceEntry] = Field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "Catalog":
        return cls.model_validate(yaml.safe_load(path.read_text()) or {})

    def get(self, name: str) -> ServiceEntry | None:
        return next((s for s in self.services if s.name == name), None)

    def to_source(self, source: Source, name: str) -> str:
        entry = self.get(name)
        return entry.labels.get(source, name) if entry else name

    def from_source(self, source: Source, value: str) -> str:
        for s in self.services:
            if s.labels.get(source) == value:
                return s.name
        return value

    def repos(self) -> dict[str, str]:
        return {s.name: s.repo for s in self.services if s.repo}


EMPTY = Catalog()
