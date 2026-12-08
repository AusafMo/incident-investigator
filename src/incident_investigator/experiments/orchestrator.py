"""The orchestrator's control loop. The planning itself is done by the orchestrator agent; this module
owns phases, the task DAG, parallel dispatch, budgets, termination and recovery.

    round:  [hypothesize]* -> plan -> dispatch (parallel) -> reconcile? -> reason -> critique
            * round 1 only, when the incident carries an error signature (hypothesis-first mode)
    stop:   critic approves and the computed checks pass  -> conclusive
            any cap reached first                         -> report from what is known (inconclusive)
            (a cap never interrupts a round: data tools stop, but the round's assessment completes)
"""

import asyncio
from typing import Any

from incident_investigator.application import assessment, recheck
from incident_investigator.application.agents.runtime import AgentFailure, ClientFactory
from incident_investigator.application.intent import (
    Approve,
    Budget,
    Challenge,
    Inform,
    ProposeHypotheses,
    Refuse,
    RequestEvidence,
)
from incident_investigator.application.render import to_slack
from incident_investigator.application.report_builder import build_report
from incident_investigator.application.run_context import RunContext
from incident_investigator.domain.events import EventType
from incident_investigator.domain.evidence import Evidence, SourceKind
from incident_investigator.domain.graph import Phase, Task, TaskStatus
from incident_investigator.domain.incident import Mode
from incident_investigator.domain.ledger import ResolutionStatus
from incident_investigator.domain.report import Report
from incident_investigator.infrastructure.connectors.notify.slack import SlackNotifier
from incident_investigator.experiments.runtime import A2ARuntime
from incident_investigator.infrastructure.llm.client import request_options

ME = "orchestrator"
# A planned request never gets fewer data queries than this: a survey plus one zoom-in needs about four.
MIN_SPECIALIST_CALLS = 4


class Orchestrator:
    def __init__(self, ctx: RunContext, runtime: A2ARuntime, *, slack: SlackNotifier | None = None,
                 checkpoint=None, resume_from: dict[str, Any] | None = None) -> None:
        self.ctx = ctx
        self.rt = runtime
        self.slack = slack
        self.state = ctx.state
        self.challenge: Challenge | None = None
        self.approval: Approve | None = None
        self.slack_ts: str | None = None
        self.insufficient: Refuse | None = None
        self.last_ranking: ProposeHypotheses | None = None
        self.checkpoint = checkpoint  # callable(dict) persisting a checkpoint, or None
        self.resume_from = resume_from

    # --- entry point ---------------------------------------------------------------------------------
    async def run(self) -> Report:
        inc = self.state.incident
        if self.resume_from is not None:
            raw = self.resume_from.get("challenge")
            self.challenge = Challenge.model_validate(raw) if raw else None
            self.ctx.evidence_calls.update(self.resume_from.get("evidence_calls") or {})
            self.ctx.bus.emit(EventType.RUN_RESUMED, agent=ME, round=self.state.round + 1,
                              worker=self.resume_from.get("worker"), system=self.ctx.system,
                              caps=self.state.caps.model_dump())
            await self._notify(f"Resuming {inc.id} at round {self.state.round + 1} on another worker.")
        else:
            self.ctx.bus.emit(EventType.RUN_STARTED, agent=ME, incident=inc.model_dump(mode="json"),
                              mode=str(inc.mode), system=self.ctx.system, caps=self.state.caps.model_dump())
            self._register_intake_evidence()
            await self._notify(f"Investigating {inc.id} ({inc.severity}): {inc.title}. "
                               f"Starting {'from the reported error' if inc.mode == Mode.HYPOTHESIS_FIRST else 'with a survey'}.")
        reason = "unknown"
        try:
            reason = await self._loop()
        except Exception as exc:  # last-resort recovery: still produce a report
            self.state.failures.append({"what": "orchestrator", "error": f"{type(exc).__name__}: {exc}"[:300]})
            reason = f"error: {type(exc).__name__}"
        report = await self._report(reason)
        return report

    async def _loop(self) -> str:
        while True:
            if not self.state.usage.can_start_round(self.state.caps):
                if self.challenge is not None and self.state.usage.exceeded(self.state.caps) is None \
                        and self.ctx.extension_available:
                    self.ctx.extension_used = True
                    self.state.caps.rounds += 1
                    self.ctx.bus.emit(EventType.BUDGET_TICK, agent=ME, extension="one extra round earned by progress",
                                      usage=self.state.usage.model_dump(), caps=self.state.caps.model_dump())
                else:
                    return f"budget: {self.state.usage.exceeded(self.state.caps) or 'rounds'}"
            self._save_checkpoint()
            self.state.round += 1
            self.state.usage.rounds = self.state.round
            self.state.critic_approved = False
            r = self.state.round
            start = assessment.board(self.state).top
            self.ctx.round_start_leader = (start.hypothesis_id, start.probability) if start else (None, 0.0)

            if r == 1 and self.state.incident.mode == Mode.HYPOTHESIS_FIRST:
                self._phase(Phase.HYPOTHESIZE)
                await self._reason(initial=True)

            self._phase(Phase.SURVEY if not self.state.board.hypotheses else Phase.HYPOTHESIZE)
            requests = await self._plan()

            self._phase(Phase.EXECUTE)
            await self._dispatch(requests)
            # Caps stop new rounds, not the assessment of evidence already gathered in this one.

            if any(c.status == ResolutionStatus.OPEN for c in self.state.ledger.contradictions.values()):
                self._phase(Phase.RECONCILE)
                await self._reconcile()

            self._phase(Phase.SCORE)
            ranking = await self._reason(initial=False)

            self._phase(Phase.CRITIQUE)
            verdict = await self._critique(ranking)
            await self._progress_update()
            if isinstance(verdict, Refuse):
                self.insufficient = verdict
                return "verifier: evidence insufficient"
            if isinstance(verdict, Approve) and verdict.target == "no_incident":
                self.approval = verdict
                self.state.critic_approved = False
                return "critic concluded no incident"
            if isinstance(verdict, Approve) and assessment.check(self.state).conclusive:
                self.approval = verdict
                return "critic approved; all checks passed"
            if (spent := self._spent()):
                return spent

    # --- steps ---------------------------------------------------------------------------------------
    async def _plan(self) -> list[dict[str, Any]]:
        r = self.state.round
        hyp_ids = sorted(self.state.board.hypotheses) or ["survey"]
        question = f"Plan round {r}. Mode: {self.state.incident.mode}."
        if self.last_ranking is not None and self.last_ranking.next_test and self.last_ranking.next_test.lower() != "none":
            question += (f" The reasoning agent's leading theory is {self.last_ranking.leader}; it would be refuted by: "
                         f"{self.last_ranking.falsifier}. Its next discriminating test: {self.last_ranking.next_test}.")
        if self.challenge:
            question += (f" The critic challenged {self.challenge.target}: {self.challenge.gap} "
                         f"Question to answer: {self.challenge.question} (refutes if: {self.challenge.refutes_if}; "
                         f"suggested agent: {self.challenge.recipient}).")
        intent = self._request(ME, question, hyp_ids, "submit_plan with at most one request per specialist",
                               "plan submitted", tool_calls=4)
        plan = await self._ask(intent, purpose="plan the round")
        if isinstance(plan, list) and plan:
            return plan
        return self._fallback_plan()

    def _fallback_plan(self) -> list[dict[str, Any]]:
        """Used when the planner fails: answer the challenge directly, or run a standard survey."""
        if self.challenge and self.challenge.recipient in ("observability", "change"):
            return [{"ask": self.challenge.recipient, "question": self.challenge.question,
                     "discriminates": [self.challenge.target], "expected_output": "an answer with evidence ids",
                     "done_criteria": "answered with evidence ids or marked NO_DATA", "tool_calls": 6}]
        services = ", ".join(self.state.incident.affected_services) or "the affected services"
        return [
            {"ask": "observability", "question": f"How do errors, latency, traffic and saturation of {services} and "
                                                 f"their dependencies compare with baseline, and when did they change?",
             "discriminates": ["survey"], "expected_output": "signals vs baseline with change times",
             "done_criteria": "each signal answered with evidence ids or NO_DATA", "tool_calls": 8},
            {"ask": "change", "question": f"What changed (deploys, config, flags) on {services} and their dependencies "
                                          f"in the last 72 hours, and are there related tickets or past incidents?",
             "discriminates": ["survey"], "expected_output": "changes with times and diffs",
             "done_criteria": "changes listed with evidence ids or NO_DATA", "tool_calls": 8},
        ]

    async def _dispatch(self, plan: list[dict[str, Any]]) -> None:
        view = assessment.describe_state(self.state)
        self.ctx.frozen_views = {item["ask"]: view for item in plan}
        jobs = []
        for item in plan:
            intent = self._request(item["ask"], item["question"], item["discriminates"], item["expected_output"],
                                   item["done_criteria"], tool_calls=max(MIN_SPECIALIST_CALLS, item.get("tool_calls", 6)))
            jobs.append(self._ask(intent, purpose=item["question"][:80]))
        try:
            await asyncio.gather(*jobs)
        finally:
            self.ctx.frozen_views = {}

    async def _reconcile(self) -> None:
        open_items = [c for c in self.state.ledger.contradictions.values() if c.status == ResolutionStatus.OPEN]
        question = "Resolve these contradictions: " + " | ".join(f"{c.id}: {c.description}" for c in open_items)
        intent = self._request("reconciler", question, [c.id for c in open_items],
                               "a resolution for each contradiction", "each contradiction resolved or marked unresolved",
                               tool_calls=6)
        await self._ask(intent, purpose="reconcile contradictions")

    async def _reason(self, *, initial: bool) -> ProposeHypotheses | None:
        hyp_ids = sorted(self.state.board.hypotheses) or ["all"]
        if initial:
            question = ("Propose at least two competing initial hypotheses from the incident report and the "
                        "reported error, including one where the error is a symptom of a cause elsewhere. "
                        "Label the intake evidence where it bears on them. Then submit_ranking.")
        else:
            question = ("Propose or refine hypotheses where the new evidence suggests a mechanism not yet covered, "
                        "label every piece of evidence that bears on each hypothesis, mark refuted ones, "
                        "then submit_ranking.")
        intent = self._request("reasoning", question, hyp_ids, "hypotheses and evidence labels in the shared state",
                               "ranking submitted", tool_calls=1)
        ranking = await self._ask(intent, purpose="initial hypotheses" if initial else "label and rank")
        if isinstance(ranking, ProposeHypotheses):
            self.last_ranking = ranking
            return ranking
        return None

    async def _critique(self, ranking: ProposeHypotheses | None) -> Approve | Challenge | None:
        payload = assessment.scores_payload(self.state)
        ranked = [row["id"] for row in payload["rows"]]
        if not ranked:
            self.challenge = None
            return None
        msg = ranking or ProposeHypotheses(sender="reasoning", recipient="critic", incident_id=self.state.incident.id,
                                           round=self.state.round, ranked=ranked,
                                           untested_competitors=payload["untested"], note="computed ranking")
        task = self._task("critic", "review the ranking")
        # Re-run the queries behind the leader's strongest evidence first; the critic is given the outcome.
        rc = await recheck.prepare(self.ctx, ranked[0])
        note = f"{msg.note}. {rc.describe()}" if rc and msg.note else (rc.describe() if rc else msg.note)
        msg = msg.model_copy(update={"recipient": "critic", "task_id": task.id, "round": self.state.round,
                                     "note": note})
        verdict = await self._send(msg, task)
        if isinstance(verdict, Approve):
            self.state.critic_approved = verdict.target != "no_incident"
            self.challenge = None
        elif isinstance(verdict, Refuse):
            self.challenge = None
        else:
            self.challenge = verdict if isinstance(verdict, Challenge) else None
        return verdict

    async def _report(self, reason: str) -> Report:
        self._phase(Phase.REPORT)
        self.ctx.tick_wall()
        if self.approval is not None:
            task = self._task("reporter", "write the final report")
            msg = self.approval.model_copy(update={"sender": "critic", "recipient": "reporter", "task_id": task.id})
            narrative = await self._send(msg, task)
        else:
            missing = f" The verifier named this missing evidence: {self.insufficient.partial}." if self.insufficient else ""
            question = (f"Write the final report for {self.state.incident.id}. The investigation ended without critic "
                        f"approval ({reason}). Use verdict inconclusive (or no_incident if the evidence shows nothing "
                        f"is broken) and list the missing evidence.{missing}")
            intent = self._request("reporter", question, sorted(self.state.board.hypotheses) or ["all"],
                                   "submit_report", "report submitted", tool_calls=1)
            narrative = await self._ask(intent, purpose="write the final report")
        report = build_report(self.state, system=self.ctx.system,
                              narrative=narrative if isinstance(narrative, dict) else None, termination_reason=reason)
        self._phase(Phase.DONE)
        self.ctx.bus.emit(EventType.RUN_TERMINATED, agent=ME, reason=reason, verdict=str(report.verdict),
                          usage=self.state.usage.model_dump())
        self.ctx.bus.emit(EventType.REPORT_READY, agent="reporter", report=report.model_dump(mode="json"))
        await self._notify(to_slack(report), final=True)
        return report

    # --- plumbing ------------------------------------------------------------------------------------
    def _request(self, recipient: str, question: str, discriminates: list[str], expected: str, done: str, *,
                 tool_calls: int) -> RequestEvidence:
        return RequestEvidence(sender=ME, recipient=recipient, incident_id=self.state.incident.id,
                               round=self.state.round, question=question, discriminates=discriminates or ["all"],
                               expected_output=expected, done_criteria=done,
                               budget=Budget(tool_calls=max(1, min(tool_calls, 20)), seconds=180))

    def _task(self, agent: str, purpose: str) -> Task:
        g = self.state.tasks
        prior = [t.id for t in g.in_round(self.state.round) if t.status in (TaskStatus.DONE, TaskStatus.FAILED)]
        task = g.add(Task(id=g.new_id(self.state.round, agent), agent=agent, round=self.state.round,
                          purpose=purpose, depends_on=prior[-4:]))
        self.ctx.bus.emit(EventType.TASK_UPDATED, agent=ME, task=task.model_dump(mode="json"))
        return task

    async def _ask(self, intent: RequestEvidence, *, purpose: str) -> Any:
        task = self._task(intent.recipient, purpose)
        return await self._send(intent.model_copy(update={"task_id": task.id}), task)

    async def _send(self, intent, task: Task) -> Any:
        task.intent = intent.model_dump(mode="json")
        self.state.tasks.update(task.id, TaskStatus.RUNNING)
        try:
            submission, text = await self.rt.ask(intent, task.id)
        except AgentFailure as exc:
            self.state.failures.append({"what": f"{task.agent} ({task.id})", "error": str(exc)})
            self._finish(task, TaskStatus.FAILED, error=str(exc))
            return None
        if submission is None:
            self.state.failures.append({"what": f"{task.agent} ({task.id})", "error": "finished without submitting"})
            self._finish(task, TaskStatus.FAILED, error=text[:300] if text else "no submission")
            return None
        self._finish(task, TaskStatus.DONE, result=_short(submission))
        return submission

    def _finish(self, task: Task, status: TaskStatus, *, result: str | None = None, error: str | None = None) -> None:
        self.state.tasks.update(task.id, status, result=result, error=error)
        self.ctx.bus.emit(EventType.TASK_UPDATED, agent=ME, task=task.model_dump(mode="json"))

    def _phase(self, phase: Phase) -> None:
        self.state.phase = phase
        self.ctx.bus.emit(EventType.PHASE_CHANGED, agent=ME, phase=str(phase), round=self.state.round)

    def _spent(self) -> str | None:
        self.ctx.tick_wall()
        spent = self.state.usage.exceeded(self.state.caps)
        return f"budget: {spent}" if spent else None

    def _save_checkpoint(self) -> None:
        """State at a round boundary: a resumed run restarts at the next round with nothing lost."""
        if self.checkpoint is None:
            return
        self.ctx.tick_wall()
        self.checkpoint({"state": self.state.snapshot(),
                         "challenge": self.challenge.model_dump(mode="json") if self.challenge else None,
                         "evidence_calls": recheck.recorded_calls(self.ctx),
                         "events": self.ctx.bus.start_seq + len(self.ctx.bus.events)})
        self.ctx.bus.emit(EventType.CHECKPOINT_SAVED, agent=ME, next_round=self.state.round + 1)

    def _register_intake_evidence(self) -> None:
        inc = self.state.incident
        lines = [f"{a.name} on {a.service} fired {a.fired_at.isoformat()}: {a.summary}" for a in inc.alerts]
        lines += [f"report: {r}" for r in inc.reports]
        if inc.error_signature:
            lines.append(f"error signature: {inc.error_signature}")
        lines.append(f"impact started {inc.impact_started_at.isoformat()}")
        ev = Evidence.build(kind=SourceKind.ALERT, source="intake/incident", connector="intake",
                            query={"incident": inc.id}, summary="\n".join(lines), records=[inc.model_dump(mode="json")])
        self.state.ledger.register_evidence(ev)
        self.ctx.bus.emit(EventType.TOOL_RESULT, agent=ME, tool="intake", connector="intake", status="OK",
                          evidence_id=ev.id, summary=ev.summary, args={}, completeness="complete", attempts=1,
                          cached=False, error_kind="")

    async def _progress_update(self) -> None:
        b = assessment.board(self.state)
        if b.top is None:
            text = f"Round {self.state.round} done: survey complete, no hypothesis yet."
        else:
            h = self.state.board.hypotheses[b.top.hypothesis_id]
            nxt = f" Next: {self.challenge.question}" if self.challenge else ""
            text = (f"Round {self.state.round} done. Leading: {h.statement} (P {b.top.probability:.2f}, "
                    f"{len(self.state.board.hypotheses)} hypotheses).{nxt}")
        await self._notify(text)

    async def _notify(self, text: str, *, final: bool = False) -> None:
        if self.slack is None:
            return
        try:
            ts = await self.slack.post(text, thread_ts=None if final or self.slack_ts is None else self.slack_ts)
            self.slack_ts = self.slack_ts or ts
            self.ctx.bus.emit(EventType.SLACK_POSTED, agent="reporter" if final else ME, text=text, final=final)
        except Exception as exc:  # delivery problems never fail an investigation
            self.state.failures.append({"what": "slack", "error": f"{type(exc).__name__}"})


def _short(submission: Any) -> str:
    if isinstance(submission, Inform):
        return submission.answer[:300]
    if isinstance(submission, list):
        return f"{len(submission)} requests planned"
    if hasattr(submission, "performative"):
        return str(submission.performative)
    if isinstance(submission, dict):
        return str(submission.get("verdict", ""))
    return str(submission)[:200]


async def run_multi_agent(ctx: RunContext, client_factory: ClientFactory, slack: SlackNotifier | None) -> Report:
    runtime = A2ARuntime(ctx, client_factory, default_options=request_options(ctx.settings))
    try:
        return await Orchestrator(ctx, runtime, slack=slack, checkpoint=ctx.checkpoint,
                                  resume_from=ctx.resume_from).run()
    finally:
        await runtime.aclose()
