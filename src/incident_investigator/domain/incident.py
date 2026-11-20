"""The incident as it arrives: alerts, reports and an optional error signature."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class Severity(StrEnum):
    SEV1 = "SEV1"
    SEV2 = "SEV2"
    SEV3 = "SEV3"
    SEV4 = "SEV4"


class StateRole(StrEnum):
    CREATED = "created"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class Mode(StrEnum):
    HYPOTHESIS_FIRST = "hypothesis_first"
    SURVEY_FIRST = "survey_first"


class Alert(BaseModel):
    name: str
    service: str
    fired_at: datetime
    summary: str
    resolved_at: datetime | None = None


class Incident(BaseModel):
    id: str
    title: str
    description: str
    severity: Severity
    declared_at: datetime
    # When impact began as far as alerting knows. Agents never see the fault-injection time.
    impact_started_at: datetime
    affected_services: list[str] = Field(default_factory=list)
    alerts: list[Alert] = Field(default_factory=list)
    reports: list[str] = Field(default_factory=list)
    # A concrete error message or trace excerpt, when the reporter supplied one.
    error_signature: str | None = None
    state: StateRole = StateRole.CREATED

    @property
    def mode(self) -> Mode:
        """Triage: a concrete error signature starts hypothesis-first; a symptom alone starts with a survey."""
        return Mode.HYPOTHESIS_FIRST if self.error_signature else Mode.SURVEY_FIRST
