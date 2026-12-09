"""The typed event stream. It is the only thing the console reads, and the source of run metrics."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class EventType(StrEnum):
    RUN_STARTED = "run_started"
    RUN_RESUMED = "run_resumed"
    CHECKPOINT_SAVED = "checkpoint_saved"
    PHASE_CHANGED = "phase_changed"
    AGENT_ACTIVATED = "agent_activated"
    AGENT_FAILED = "agent_failed"
    A2A_MESSAGE = "a2a_message"
    A2A_REJECTED = "a2a_rejected"
    TASK_UPDATED = "task_updated"
    TOOL_CALLED = "tool_called"
    TOOL_RESULT = "tool_result"
    TOOL_RETRY = "tool_retry"
    TOOL_REFUSED = "tool_refused"
    CIRCUIT_OPENED = "circuit_opened"
    LLM_USAGE = "llm_usage"
    LEDGER_WRITTEN = "ledger_written"
    LEDGER_REJECTED = "ledger_rejected"
    HYPOTHESES_PROPOSED = "hypotheses_proposed"
    EVIDENCE_LABELLED = "evidence_labelled"
    SCORES_UPDATED = "scores_updated"
    BUDGET_TICK = "budget_tick"
    CRITIC_VERDICT = "critic_verdict"
    SLACK_POSTED = "slack_posted"
    RUN_TERMINATED = "run_terminated"
    REPORT_READY = "report_ready"


class Event(BaseModel):
    run_id: str
    seq: int
    type: EventType
    agent: str | None = None
    # Wall-clock time, for latency and display only. Never shown to a model.
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    payload: dict[str, Any] = Field(default_factory=dict)
