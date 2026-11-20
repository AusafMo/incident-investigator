"""Shared investigation state: the task DAG plus everything agents have established.

The state is one object that every agent reads and the state tools write. `snapshot()` serialises it
after each step for checkpoints, replay and the console; `edges()` exposes it as a typed graph.
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from incident_investigator.domain.budget import BudgetCaps, BudgetUsage
from incident_investigator.domain.hypotheses import HypothesisBoard
from incident_investigator.domain.incident import Incident
from incident_investigator.domain.ledger import GateError, Ledger


class Phase(StrEnum):
    INTAKE = "intake"
    SURVEY = "survey"
    HYPOTHESIZE = "hypothesize"
    EXECUTE = "execute"
    RECONCILE = "reconcile"
    SCORE = "score"
    CRITIQUE = "critique"
    REPORT = "report"
    DONE = "done"


class TaskStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


TERMINAL = {TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.SKIPPED}


class Task(BaseModel):
    id: str
    agent: str
    round: int
    purpose: str
    depends_on: list[str] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING
    intent: dict[str, Any] | None = None
    result: str | None = None
    error: str | None = None


class TaskGraph:
    def __init__(self) -> None:
        self.tasks: dict[str, Task] = {}
        self._counters: dict[tuple[int, str], int] = {}

    def new_id(self, round: int, agent: str) -> str:
        n = self._counters.get((round, agent), 0) + 1
        self._counters[(round, agent)] = n
        return f"T{round}-{agent}-{n}"

    def add(self, task: Task) -> Task:
        missing = [d for d in task.depends_on if d not in self.tasks]
        if missing:
            raise GateError(f"Task {task.id} depends on unknown tasks: {', '.join(missing)}.")
        if task.id in self.tasks:
            raise GateError(f"Task {task.id} already exists.")
        self.tasks[task.id] = task
        return task

    def ready(self) -> list[Task]:
        """Pending tasks whose dependencies have all finished (a failed dependency still releases them)."""
        return [t for t in self.tasks.values()
                if t.status == TaskStatus.PENDING and all(self.tasks[d].status in TERMINAL for d in t.depends_on)]

    def update(self, task_id: str, status: TaskStatus, *, result: str | None = None, error: str | None = None) -> Task:
        task = self.tasks[task_id]
        task.status, task.result, task.error = status, result or task.result, error or task.error
        return task

    def in_round(self, round: int) -> list[Task]:
        return [t for t in self.tasks.values() if t.round == round]


class InvestigationState:
    def __init__(self, incident: Incident, caps: BudgetCaps | None = None) -> None:
        self.incident = incident
        self.ledger = Ledger()
        self.board = HypothesisBoard()
        self.tasks = TaskGraph()
        self.caps = caps or BudgetCaps()
        self.usage = BudgetUsage()
        self.phase = Phase.INTAKE
        self.round = 0
        self.critic_approved = False
        self.failures: list[dict[str, Any]] = []
        # Service catalogue from the system context; hypotheses must name one of these.
        self.known_services: set[str] = set()

    def edges(self) -> list[tuple[str, str, str]]:
        """(source, relation, target) triples: labels, citations, derivations and task dependencies."""
        out: list[tuple[str, str, str]] = []
        for label in self.board.labels.values():
            out.append((label.evidence_id, str(label.relation), label.hypothesis_id))
        for fact in self.ledger.facts.values():
            out += [(fact.id, "cites", e) for e in fact.evidence_ids]
        for inf in self.ledger.inferences.values():
            out += [(inf.id, "derived_from", f) for f in inf.fact_ids]
        for c in self.ledger.contradictions.values():
            out += [(c.id, "between", e) for e in c.evidence_ids]
        for task in self.tasks.tasks.values():
            out += [(task.id, "depends_on", d) for d in task.depends_on]
        return out

    def snapshot(self) -> dict[str, Any]:
        lg = self.ledger
        return {
            "incident_id": self.incident.id,
            "known_services": sorted(self.known_services),
            "phase": str(self.phase),
            "round": self.round,
            "critic_approved": self.critic_approved,
            "usage": self.usage.model_dump(),
            "caps": self.caps.model_dump(),
            "evidence": {k: v.model_dump(mode="json") for k, v in lg.evidence.items()},
            "facts": [f.model_dump() for f in lg.facts.values()],
            "inferences": [i.model_dump() for i in lg.inferences.values()],
            "assumptions": [a.model_dump() for a in lg.assumptions.values()],
            "contradictions": [c.model_dump() for c in lg.contradictions.values()],
            "questions": [q.model_dump() for q in lg.questions.values()],
            "hypotheses": [h.model_dump() for h in self.board.hypotheses.values()],
            "labels": [l.model_dump() for l in self.board.labels.values()],
            "tasks": [t.model_dump() for t in self.tasks.tasks.values()],
            "failures": list(self.failures),
        }

    @classmethod
    def from_snapshot(cls, incident: Incident, snap: dict[str, Any]) -> "InvestigationState":
        """Rebuild the shared state from a checkpoint (used to resume a run on another worker)."""
        from incident_investigator.domain.evidence import Evidence
        from incident_investigator.domain.hypotheses import EvidenceLabel, Hypothesis
        from incident_investigator.domain.ledger import Assumption, Contradiction, Fact, Inference, OpenQuestion

        state = cls(incident, BudgetCaps(**snap["caps"]))
        state.usage = BudgetUsage(**snap["usage"])
        state.phase, state.round = Phase(snap["phase"]), snap["round"]
        state.critic_approved = snap["critic_approved"]
        state.failures = list(snap["failures"])
        state.known_services = set(snap.get("known_services", []))
        lg = state.ledger
        lg.evidence = {k: Evidence.model_validate(v) for k, v in snap["evidence"].items()}
        lg.facts = {d["id"]: Fact.model_validate(d) for d in snap["facts"]}
        lg.inferences = {d["id"]: Inference.model_validate(d) for d in snap["inferences"]}
        lg.assumptions = {d["id"]: Assumption.model_validate(d) for d in snap["assumptions"]}
        lg.contradictions = {d["id"]: Contradiction.model_validate(d) for d in snap["contradictions"]}
        lg.questions = {d["id"]: OpenQuestion.model_validate(d) for d in snap["questions"]}
        state.board.hypotheses = {d["id"]: Hypothesis.model_validate(d) for d in snap["hypotheses"]}
        state.board.labels = {(d["evidence_id"], d["hypothesis_id"]): EvidenceLabel.model_validate(d)
                              for d in snap["labels"]}
        for d in snap["tasks"]:
            task = Task.model_validate(d)
            state.tasks.tasks[task.id] = task
            key = (task.round, task.agent)
            state.tasks._counters[key] = max(state.tasks._counters.get(key, 0), int(task.id.rsplit("-", 1)[1]))
        return state
