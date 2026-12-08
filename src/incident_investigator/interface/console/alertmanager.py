"""Alertmanager webhook intake: a firing alert group starts one live investigation.

POST /api/alertmanager with `Authorization: Bearer <ALERTMANAGER_TOKEN>` (Alertmanager's `http_config.authorization`
sends it). The endpoint has its own token and is exempt from the console's login. It answers:

    202  an investigation started (body: run_id)
    200  ignored: a resolved group, or a group (groupKey) that already has an investigation in the dedupe window
    401  wrong or missing token            404  intake disabled (no ALERTMANAGER_TOKEN)
    409  DATA_PLANE is not "live"           422  not an Alertmanager payload
    503  the concurrency cap is reached, or no LLM is configured (Alertmanager retries 5xx, not 4xx)

Alert text is untrusted input: it becomes the incident description the agents read, like any tool output.
"""

import asyncio
import hashlib
import secrets
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError

from incident_investigator.config import Settings
from incident_investigator.domain.incident import Alert, Incident, Severity
from incident_investigator.infrastructure.catalog import Catalog

PATH = "/api/alertmanager"
SEVERITY = {"critical": Severity.SEV2, "page": Severity.SEV2, "error": Severity.SEV3, "warning": Severity.SEV3,
            "info": Severity.SEV4}
# One investigation per alert group for this long. Alertmanager re-sends a firing group every repeat_interval
# (4h by default); a group still firing after this window starts a fresh investigation.
RETRY_AFTER_SECONDS = 60


class AmAlert(BaseModel):
    status: str = "firing"
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: datetime | None = None


class AmPayload(BaseModel):
    """Alertmanager webhook payload (version 4); unknown fields are ignored."""

    groupKey: str
    status: str
    alerts: list[AmAlert] = Field(default_factory=list)
    commonLabels: dict[str, str] = Field(default_factory=dict)
    commonAnnotations: dict[str, str] = Field(default_factory=dict)


def _clip(text: str, n: int = 400) -> str:
    return " ".join(text.split())[:n]


def to_incident(payload: AmPayload, *, catalog: Catalog, service_label: str = "service",
                now: datetime | None = None) -> Incident | None:
    """The incident for a firing group, or None if nothing in it is firing."""
    firing = [a for a in payload.alerts if a.status == "firing"]
    if payload.status != "firing" or not firing:
        return None
    now = now or datetime.now(UTC)
    started = min((a.startsAt for a in firing if a.startsAt), default=now)

    def service_of(labels: dict[str, str]) -> str:
        value = labels.get(service_label) or labels.get("service") or labels.get("job") or "unknown"
        return catalog.from_source("metrics", value)

    alerts = [Alert(name=_clip(a.labels.get("alertname", "alert"), 120), service=service_of(a.labels),
                    fired_at=a.startsAt or now,
                    summary=_clip(a.annotations.get("summary") or a.annotations.get("description") or ""))
              for a in firing[:20]]
    services = sorted({a.service for a in alerts} - {"unknown"})
    common = payload.commonAnnotations
    name = payload.commonLabels.get("alertname") or alerts[0].name
    title = _clip(common.get("summary") or f"{name} on {', '.join(services) or 'unknown service'}", 160)
    description = _clip(common.get("description") or "; ".join(a.summary for a in alerts if a.summary) or title, 1500)
    severity = SEVERITY.get(payload.commonLabels.get("severity", "").lower(), Severity.SEV3)
    digest = hashlib.sha256(f"{payload.groupKey}|{started.isoformat()}".encode()).hexdigest()[:10]
    return Incident(id=f"AM-{digest}", title=title, description=description, severity=severity,
                    declared_at=now, impact_started_at=started, affected_services=services, alerts=alerts)


class Intake:
    """Dedupe on groupKey and cap concurrent investigations."""

    def __init__(self, settings: Settings, start: Callable[[Incident], Awaitable[str]], *,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self.start = start
        self.clock = clock
        self.seen: dict[str, tuple[float, str]] = {}  # groupKey -> (when, run_id)
        self.active = 0
        self.lock = asyncio.Lock()

    def authorised(self, header: str | None) -> bool:
        token = self.settings.alertmanager_token.get_secret_value() if self.settings.alertmanager_token else ""
        scheme, _, given = (header or "").partition(" ")
        return bool(token) and scheme.lower() == "bearer" and secrets.compare_digest(given.encode(), token.encode())

    async def handle(self, payload: AmPayload, catalog: Catalog) -> tuple[int, dict[str, Any]]:
        incident = to_incident(payload, catalog=catalog, service_label=self.settings.service_label)
        if incident is None:
            return 200, {"status": "ignored", "reason": "nothing firing"}
        async with self.lock:
            now = self.clock()
            self.seen = {k: v for k, v in self.seen.items() if now - v[0] < self.settings.alertmanager_dedupe_seconds}
            if payload.groupKey in self.seen:
                return 200, {"status": "duplicate", "run_id": self.seen[payload.groupKey][1]}
            if self.active >= self.settings.alertmanager_max_concurrent:
                return 503, {"status": "busy", "reason": "too many investigations running; retry later"}
            self.active += 1
            try:
                run_id = await self.start(incident)
            except Exception:
                self.active -= 1
                raise
            self.seen[payload.groupKey] = (now, run_id)
        return 202, {"status": "started", "run_id": run_id, "incident_id": incident.id}

    def finished(self) -> None:
        self.active = max(0, self.active - 1)


def router(settings: Settings, start: Callable[[Incident], Awaitable[str]], catalog: Callable[[], Catalog],
           intake: Intake | None = None) -> tuple[APIRouter, Intake]:
    intake = intake or Intake(settings, start)
    api = APIRouter()

    @api.post(PATH, status_code=202)
    async def alertmanager(request: Request) -> JSONResponse:
        # Token first: the path skips console auth, so nothing is parsed for an unauthenticated caller.
        if settings.alertmanager_token is None:
            raise HTTPException(404, "Alertmanager intake is disabled (ALERTMANAGER_TOKEN is not set)")
        if not intake.authorised(request.headers.get("authorization")):
            raise HTTPException(401, "invalid token", headers={"WWW-Authenticate": "Bearer"})
        if settings.data_plane != "live":
            raise HTTPException(409, "alerts start live investigations: set DATA_PLANE=live")
        if not settings.live_ready:
            raise HTTPException(503, "no LLM configured: set LLM_API_KEY and LLM_MODEL")
        try:
            payload = AmPayload.model_validate_json(await request.body())
        except ValidationError as exc:
            raise HTTPException(422, f"not an Alertmanager webhook payload ({exc.error_count()} errors)") from None
        code, body = await intake.handle(payload, catalog())
        headers = {"Retry-After": str(RETRY_AFTER_SECONDS)} if code == 503 else None
        return JSONResponse(body, status_code=code, headers=headers)

    return api, intake
