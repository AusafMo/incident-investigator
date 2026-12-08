"""Everything one investigation run shares: state, data plane, event bus and agent submissions."""

import asyncio
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from incident_investigator.config import Settings
from incident_investigator.domain.events import Event, EventType
from incident_investigator.domain.graph import InvestigationState
from incident_investigator.infrastructure.connectors.registry import DataPlane

Sink = Callable[[Event], None]

# The agent whose work is executing, so events from shared components are attributed correctly.
current_agent: ContextVar[str | None] = ContextVar("current_agent", default=None)


class EventBus:
    """Ordered, append-only event log with live subscribers (the console) and sinks (the run log)."""

    def __init__(self, run_id: str, sinks: list[Sink] | None = None, *, start_seq: int = 0) -> None:
        self.run_id = run_id
        self.start_seq = start_seq
        self.events: list[Event] = []
        self.sinks = list(sinks or [])
        self._subscribers: list[asyncio.Queue[Event | None]] = []

    def emit(self, type: EventType | str, *, agent: str | None = None, **payload: Any) -> Event:
        event = Event(run_id=self.run_id, seq=self.start_seq + len(self.events), type=EventType(type),
                      agent=agent or current_agent.get(), payload=payload)
        self.events.append(event)
        for sink in self.sinks:
            sink(event)
        for queue in self._subscribers:
            queue.put_nowait(event)
        return event

    def subscribe(self) -> asyncio.Queue[Event | None]:
        queue: asyncio.Queue[Event | None] = asyncio.Queue()
        for event in self.events:
            queue.put_nowait(event)
        self._subscribers.append(queue)
        return queue

    def close(self) -> None:
        for queue in self._subscribers:
            queue.put_nowait(None)


@dataclass
class RunContext:
    run_id: str
    system: str
    state: InvestigationState
    data: DataPlane
    bus: EventBus
    settings: Settings
    # agent name -> id of the task it is working on (one task per agent at a time)
    current_task: dict[str, str] = field(default_factory=dict)
    # task id -> what the agent submitted through its submit tool
    submissions: dict[str, Any] = field(default_factory=dict)
    # agent -> state view frozen when a parallel round was dispatched (keeps prompts independent of timing)
    frozen_views: dict[str, str] = field(default_factory=dict)
    # Verifier bookkeeping: questions already asked, and whether a progress-earned extra round is still available.
    challenge_questions: list[str] = field(default_factory=list)
    # (tool, status) of every data-tool call: the sources a "missing evidence" claim may cite.
    tool_outcomes: list[tuple[str, str]] = field(default_factory=list)
    round_start_leader: tuple[str | None, float] = (None, 0.0)
    extension_used: bool = False
    # Evidence re-check (application/recheck.py): the latest result per hypothesis, outcomes already known per
    # evidence id, and evidence id -> recorded data-tool call restored from a checkpoint.
    rechecks: dict[str, Any] = field(default_factory=dict)
    recheck_memo: dict[str, Any] = field(default_factory=dict)
    evidence_calls: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Data queries admitted but not finished yet. Budget checks count them, so parallel calls near the cap cannot
    # all pass on the same count (and spend the critic's reserved re-check queries).
    queries_in_flight: int = 0

    @property
    def extension_available(self) -> bool:
        """One extra round is earned only if the current round moved the investigation: the leader changed or its
        probability rose by at least 0.15. A run that is not converging stops at the round cap."""
        if self.extension_used or not self.state.caps.extension:
            return False
        from incident_investigator.application import assessment  # local import: assessment imports this module's deps

        board = assessment.board(self.state)
        if board.top is None:
            return False
        leader, p = self.round_start_leader
        return board.top.hypothesis_id != leader or board.top.probability - p >= 0.15
    started: float = field(default_factory=time.monotonic)
    # Persistence hooks for multi-worker runs (set by the service layer).
    checkpoint: Callable[[dict[str, Any]], Any] | None = None
    resume_from: dict[str, Any] | None = None

    def tick_wall(self) -> None:
        self.state.usage.wall_seconds = time.monotonic() - self.started

    def budget_event(self) -> None:
        self.tick_wall()
        self.bus.emit(EventType.BUDGET_TICK, usage=self.state.usage.model_dump(), caps=self.state.caps.model_dump())

    def task_for(self, agent: str) -> str:
        return self.current_task.get(agent, f"adhoc-{agent}")
