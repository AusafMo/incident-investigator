"""The tools agents call. Data tools query connectors; state tools are the only way to change the ledger.

Every data result's evidence is registered in the ledger (so only real ids can be cited later) and
counted against the run budget. State tools raise `GateError` on a refused write; MAF hands the
message back to the model, and the tool-guard middleware caps how often that can repeat.
"""

from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, ValidationError

from incident_investigator.application import assessment
from incident_investigator.application.intent import Approve, Challenge, Inform, ProposeHypotheses, Refuse
from incident_investigator.application.run_context import RunContext
from incident_investigator.domain.events import EventType
from incident_investigator.domain.evidence import ToolResult
from incident_investigator.domain.hypotheses import Directness, EvidenceLabel, HypothesisStatus, Relation, Strength
from incident_investigator.domain.ledger import GateError, ResolutionStatus
from incident_investigator.domain.taxonomy import FaultCategory

Service = Annotated[str, Field(description="Service name exactly as it appears in the topology, e.g. payments-api")]
Start = Annotated[str, Field(description="Window start, UTC ISO-8601, e.g. 2026-11-20T09:50:00Z")]
End = Annotated[str, Field(description="Window end, UTC ISO-8601")]
EvidenceIds = Annotated[list[str], Field(description="Evidence ids exactly as returned by tools, e.g. ev:met-1a2b3c4d")]

# Names of tools that query data sources (count against the tool-call budget).
DATA_TOOLS = {"list_metrics", "query_metric", "query_logs", "search_traces", "list_deployments", "compare_versions",
              "flag_history", "search_tickets", "get_topology", "get_baselines", "similar_incidents", "search_error",
              "scan_metrics", "scan_errors", "find_services", "describe_object", "object_changes"}
Pivot = Annotated[str, Field(description="When the problem started (usually the incident's impact start), UTC ISO-8601")]
# From round 2, or once half the data budget is spent, the board holds a leader and at most two rivals.
MAX_ACTIVE_FROM_ROUND_2 = 3
NONE_AVAILABLE = "none_available"


def check_missing(ctx: RunContext, items: list[str]) -> None:
    """A "missing evidence" claim must name its source: "<data tool>: detail" for a tool that was called and failed,
    returned no data or partial data, or "none_available: detail" for data no connector offers. Blocks demands for
    evidence that a tool could have fetched but nobody asked for."""
    aliases = {"topology": "get_topology", "baselines": "get_baselines"}  # connector op name -> tool name
    failed = {aliases.get(tool, tool) for tool, status in ctx.tool_outcomes if status != "OK"}
    available = DATA_TOOLS - ctx.data.missing_tools()
    for item in items:
        source, _, detail = item.partition(":")
        source = source.strip()
        if len(detail.strip()) < 10:
            raise GateError(f'Missing evidence must read "<source>: <what>", got {item[:80]!r}.')
        if source == NONE_AVAILABLE:
            continue
        if source not in available:
            raise GateError(f"Unknown source {source!r}: name a data tool or {NONE_AVAILABLE}.")
        if source not in failed:
            raise GateError(f"{source} never failed or returned empty in this run: query it instead of listing it "
                            f"as missing.")


def _ingest(ctx: RunContext, agent: str, result: ToolResult) -> str:
    ctx.tool_outcomes.append((result.tool, str(result.status)))
    if result.evidence is not None:
        ctx.state.ledger.register_evidence(result.evidence)
    if not result.cached:
        ctx.state.usage.tool_calls += 1
        if result.tool == "search_error":
            ctx.state.usage.web_searches += 1
    ctx.budget_event()
    return result.for_model()


def data_tools(ctx: RunContext, agent: str, categories: set[str]) -> list[Callable[..., Any]]:
    d = ctx.data
    categories = set(categories) & d.categories()  # a source that is not configured offers no tools
    tools: list[Callable[..., Any]] = []

    if "observability/metrics" in categories:
        async def list_metrics(service: Service) -> str:
            """List the metric names available for a service (discovery only; not citable evidence)."""
            result = await d.metrics.list_metrics(service)
            ctx.state.usage.tool_calls += 0 if result.cached else 1
            ctx.budget_event()
            return result.evidence.summary if result.evidence else result.for_model()

        async def query_metric(service: Service, metric: Annotated[str, Field(description="Metric name from list_metrics")],
                               start: Start, end: End) -> str:
            """One metric for one service over a window: min/max/mean, last value and the largest level shift."""
            return _ingest(ctx, agent, await d.metrics.query_metric(service, metric, start, end))
        async def scan_metrics(start: Start, end: End, pivot: Pivot) -> str:
            """Every metric series of every service, ranked by how far it moved after the pivot. Use it first to see
            WHERE things changed, before querying individual services."""
            return _ingest(ctx, agent, await d.metrics.scan_metrics(start, end, pivot))
        tools += [list_metrics, query_metric, scan_metrics]

    if "observability/logs" in categories:
        async def query_logs(service: Service, start: Start, end: End,
                             level: Annotated[str | None, Field(description="ERROR, WARN or INFO; omit for all")] = None,
                             contains: Annotated[str | None, Field(description="Exact substring to match")] = None) -> str:
            """Log lines for a service over a window, grouped into repeated messages with counts and time spans."""
            return _ingest(ctx, agent, await d.logs.query_logs(service, start, end, level=level, contains=contains))
        async def scan_errors(start: Start, end: End, pivot: Pivot) -> str:
            """WARN and ERROR log lines across every service, counted before and after the pivot, largest increase
            first, with each service's most common new message. Use it to find which services are actually failing."""
            return _ingest(ctx, agent, await d.logs.scan_errors(start, end, pivot))
        tools += [query_logs, scan_errors]

    if "observability/traces" in categories:
        async def search_traces(service: Service, start: Start, end: End,
                                status: Annotated[Literal["ok", "error"] | None, Field(description="Filter by status")] = None) -> str:
            """Spans for a service: counts, error count, p50/p99 duration, common operations and attributes."""
            return _ingest(ctx, agent, await d.traces.search_traces(service, start, end, status=status))
        tools.append(search_traces)

    if "change/deploys" in categories:
        async def list_deployments(service: Service, start: Start, end: End) -> str:
            """Production deployments of a service in a window, with status timeline (rollout start vs pipeline completion) and the previous version."""
            return _ingest(ctx, agent, await d.deploys.list_deployments(service, start, end))
        tools.append(list_deployments)

    if "change/config" in categories:
        async def compare_versions(service: Service, base: Annotated[str, Field(description="Older ref, e.g. v1.2.0")],
                                   head: Annotated[str, Field(description="Newer ref")]) -> str:
            """Code and config diff between two versions of a service."""
            return _ingest(ctx, agent, await d.diffs.compare_versions(service, base, head))
        tools.append(compare_versions)

    if "change/flags" in categories:
        async def flag_history(start: Start, end: End, service: Service | None = None) -> str:
            """Feature-flag changes (created, enabled, rollout %, disabled) in a window."""
            return _ingest(ctx, agent, await d.flags.flag_history(start, end, service=service))
        tools.append(flag_history)

    if "work/issues" in categories:
        async def search_tickets(query: Annotated[str, Field(description="Words to search for")], start: Start, end: End) -> str:
            """Tickets and customer reports matching the words. Reports are claims by people, not measurements."""
            return _ingest(ctx, agent, await d.tickets.search_tickets(query, start, end))
        tools.append(search_tickets)

    if "knowledge/context" in categories:
        async def get_topology(service: Service, depth: Annotated[int, Field(ge=1, le=3)] = 1) -> str:
            """Services connected to this one (dependencies and dependants), with owners and tiers."""
            return _ingest(ctx, agent, await d.context.topology(service, depth))

        async def get_baselines(service: Service) -> str:
            """Normal values of key metrics for a service, its SLO and runbook notes."""
            return _ingest(ctx, agent, await d.context.baselines(service))
        tools += [get_topology, get_baselines]
        if hasattr(d.context, "find_services"):
            async def find_services(query: Annotated[str, Field(description="A partial or approximate service name")]) -> str:
                """Find services in the catalogue by partial or approximate name, with their dependencies."""
                return _ingest(ctx, agent, await d.context.find_services(query))
            tools.append(find_services)

    if "knowledge/incidents" in categories:
        async def similar_incidents(query: Annotated[str, Field(description="Symptoms to match")], service: Service | None = None) -> str:
            """Past incidents with similar symptoms. A hint about where to look, never proof of today's cause."""
            return _ingest(ctx, agent, await d.history.similar_incidents(query, service))
        tools.append(similar_incidents)

    if "infrastructure/kubernetes" in categories:
        async def describe_object(kind: Annotated[str, Field(description="Deployment, Service, ConfigMap, Secret, "
                                                                         "NetworkPolicy, ResourceQuota, ...")],
                                  name: Annotated[str, Field(description="Object name, e.g. the service name")]) -> str:
            """The current spec of a Kubernetes object: env vars, ports, resources, selectors, quota limits, policies."""
            return _ingest(ctx, agent, await d.kubernetes.describe_object(kind, name))

        async def object_changes(start: Start, end: End,
                                 kind: Annotated[str | None, Field(description="Limit to one kind")] = None) -> str:
            """Kubernetes objects whose spec changed in the window, with a line diff of what changed."""
            return _ingest(ctx, agent, await d.kubernetes.object_changes(start, end, kind=kind))
        tools += [describe_object, object_changes]

    if "external/web" in categories:
        async def search_error(error: Annotated[str, Field(description="The exact error text, as logged")],
                               library: Annotated[str, Field(description="Library or component that raised it")],
                               resolves: Annotated[str, Field(description="The specific unknown this search resolves")]) -> str:
            """Web search for an exact error string (issue trackers, docs, changelogs). Only for errors you cannot
            interpret from general knowledge. Limited to a couple of searches per investigation."""
            return _ingest(ctx, agent, await d.web.search_error(error, library, resolves))
        tools.append(search_error)
    return tools


class PlannedRequest(BaseModel):
    ask: Literal["observability", "change"]
    question: str = Field(min_length=10, description="One concrete question")
    discriminates: list[str] = Field(min_length=1, description='Hypothesis ids it separates, or ["survey"]')
    expected_output: str = Field(min_length=5)
    done_criteria: str = Field(min_length=5)
    tool_calls: int = Field(default=6, ge=1, le=12)


class LabelInput(BaseModel):
    evidence_id: str
    hypothesis_id: str
    relation: Literal["supports", "contradicts"]
    directness: Literal["direct", "correlated", "temporal"] = Field(
        description="direct: shows the mechanism itself; correlated: co-occurs with it; temporal: timing only")
    strength: Literal["strong", "moderate", "weak"]
    rationale: str = Field(min_length=5, description="One sentence on why")


class LessonInput(BaseModel):
    service: str = Field(description="Service the lesson is about")
    lesson: str = Field(min_length=15, description="A short, reusable note for future investigations")


class ActionInput(BaseModel):
    action: str = Field(min_length=8, description="What to do, as an instruction")
    rationale: str = Field(min_length=8, description="Why, in one sentence")
    fact_ids: list[str] = Field(default_factory=list, description="Facts (F-...) this action rests on")


def state_tools(ctx: RunContext, agent: str, allowed: set[str]) -> list[Callable[..., Any]]:
    """State tools for one agent. `allowed` names the subset this role may use."""
    st, lg, bus = ctx.state, ctx.state.ledger, ctx.bus

    def written(kind: str, entry: BaseModel) -> None:
        bus.emit(EventType.LEDGER_WRITTEN, agent=agent, kind=kind, entry=entry.model_dump(mode="json"))

    def scores() -> None:
        bus.emit(EventType.SCORES_UPDATED, agent=agent, **assessment.scores_payload(st))

    def record_fact(claim: Annotated[str, Field(description="One observed fact, as a full sentence")],
                    evidence_ids: EvidenceIds) -> str:
        """Record an observed fact. It must cite evidence ids returned by tools in this investigation."""
        fact = lg.record_fact(claim, evidence_ids, by=agent, round=st.round)
        written("fact", fact)
        return f"recorded {fact.id}"

    def record_inference(claim: Annotated[str, Field(description="A conclusion drawn from recorded facts")],
                         fact_ids: Annotated[list[str], Field(description="Fact ids (F-...) it follows from")]) -> str:
        """Record an inference: something not observed directly but concluded from recorded facts."""
        inf = lg.record_inference(claim, fact_ids, by=agent, round=st.round)
        written("inference", inf)
        return f"recorded {inf.id}"

    def record_assumption(claim: Annotated[str, Field(description="Something taken as true without evidence")],
                          how_to_verify: Annotated[str, Field(description="How someone could check it")]) -> str:
        """Record an assumption explicitly, so the report separates it from facts."""
        a = lg.record_assumption(claim, how_to_verify, by=agent, round=st.round)
        written("assumption", a)
        return f"recorded {a.id}"

    def flag_contradiction(description: Annotated[str, Field(description="What disagrees with what")],
                           evidence_ids: Annotated[list[str], Field(description="At least two evidence ids that disagree")],
                           blocking_for: Annotated[list[str], Field(description="Hypothesis ids this blocks")] = []) -> str:  # noqa: B006
        """Flag two or more pieces of evidence that seem to disagree, so the reconciler examines them."""
        c = lg.flag_contradiction(description, evidence_ids, by=agent, round=st.round, blocking_for=blocking_for)
        written("contradiction", c)
        return f"flagged {c.id}"

    def resolve_contradiction(contradiction_id: str,
                              status: Annotated[Literal["explained", "one_side_wins", "both_true_scoped", "unresolved"],
                                                Field(description="How it resolves")],
                              resolution: Annotated[str, Field(description="The explanation, as a full sentence")],
                              evidence_ids: Annotated[list[str], Field(description="Extra evidence ids supporting the resolution")] = [],  # noqa: B006
                              winner: Annotated[str | None, Field(description="For one_side_wins: the evidence id that is right")] = None) -> str:
        """Resolve a flagged contradiction: explained (e.g. different event semantics, clock skew), one side wins,
        both true at different scopes, or unresolved (stays open)."""
        c = lg.resolve_contradiction(contradiction_id, ResolutionStatus(status), resolution, by=agent,
                                     evidence_ids=evidence_ids, winner=winner)
        written("contradiction", c)
        return f"{c.id} -> {c.status}"

    def add_open_question(question: str, evidence_ids: EvidenceIds = [], blocking: bool = False) -> str:  # noqa: B006
        """Record a question the evidence cannot answer yet."""
        q = lg.add_question(question, by=agent, round=st.round, evidence_ids=evidence_ids, blocking=blocking)
        written("question", q)
        return f"recorded {q.id}"

    def propose_hypothesis(statement: Annotated[str, Field(description="A specific, testable root-cause claim")],
                           service: Annotated[str, Field(description="Where the cause originates (the changed or failing "
                                                                     "service), not where the symptom appears")],
                           category: Annotated[FaultCategory, Field(description="Fault category, by WHAT changed or failed, not how it shipped: a config value -> config_change; a schema or migration -> schema_change; a flag -> feature_flag; bad_deploy only for a code defect or a broken rollout itself")],
                           upstream_considered: Annotated[str, Field(min_length=15, description="Which dependency of this "
                                                                     "service you examined, and why the chain does not "
                                                                     "start there")]) -> str:
        """Add a competing root-cause hypothesis. Its prior comes from the category, not from you."""
        active = [h for h in st.board.hypotheses.values() if h.status == HypothesisStatus.ACTIVE]
        converging = st.round >= 2 or st.usage.tool_calls >= st.caps.tool_calls / 2
        if converging and len(active) >= MAX_ACTIVE_FROM_ROUND_2:
            # Convergence: from round 2 (or half the budget) a new theory has to displace one, not pile on.
            raise GateError(f"{len(active)} hypotheses are already active. Refute or merge the weakest "
                            f"({', '.join(h.id for h in active)}) before proposing another.")
        h = st.board.propose(statement, service, category, by=agent, round=st.round,
                             known_services=st.known_services)
        bus.emit(EventType.HYPOTHESES_PROPOSED, agent=agent, hypothesis=h.model_dump(mode="json"),
                 upstream_considered=upstream_considered)
        scores()
        return f"proposed {h.id} ({h.family} family)"

    def label_evidence(labels: Annotated[list[LabelInput], Field(description="All labels for this pass, in one call")]) -> str:
        """Label how pieces of evidence bear on hypotheses, all in one call. Confidence is computed from these labels.
        Omit pairs where the evidence is irrelevant. Re-labelling a pair replaces the earlier label."""
        done, refused = [], []
        for raw in labels:
            try:
                item = LabelInput.model_validate(raw)
                label = EvidenceLabel(evidence_id=item.evidence_id, hypothesis_id=item.hypothesis_id,
                                      relation=Relation(item.relation), directness=Directness(item.directness),
                                      strength=Strength(item.strength), rationale=item.rationale,
                                      labelled_by=agent, round=st.round)
                st.board.label(label, set(lg.evidence))
            except (GateError, ValidationError) as exc:
                refused.append(f"{getattr(raw, 'evidence_id', None) or (raw.get('evidence_id') if isinstance(raw, dict) else '?')}: "
                               f"{str(exc).splitlines()[0][:160]}")
                continue
            done.append(label)
            bus.emit(EventType.EVIDENCE_LABELLED, agent=agent, label=label.model_dump(mode="json"))
        if done:
            scores()
        if not done and refused:
            raise GateError("No labels applied. " + " | ".join(refused))
        return f"labelled {len(done)}" + (f"; refused {len(refused)}: " + " | ".join(refused) if refused else "")

    def set_hypothesis_status(hypothesis_id: str, status: Literal["active", "refuted", "merged"],
                              merged_into: str | None = None) -> str:
        """Mark a hypothesis refuted (direct evidence against it) or merged into another."""
        h = st.board.set_status(hypothesis_id, HypothesisStatus(status), merged_into)
        scores()
        return f"{h.id} -> {h.status}"

    def view_state() -> str:
        """The current investigation: evidence, facts, contradictions, hypotheses with computed probabilities."""
        frozen = ctx.frozen_views.get(agent)
        if frozen is None:
            return assessment.describe_state(st)
        # In a parallel round: the state as planned, plus this agent's own writes (never a peer's in-flight work).
        own = [f"  {f.id}: {f.claim} [{', '.join(f.evidence_ids)}]" for f in lg.facts.values()
               if f.recorded_by == agent and f.round == st.round]
        own += [f"  {c.id} [{c.status}] {c.description}" for c in lg.contradictions.values()
                if c.recorded_by == agent and c.round == st.round]
        return frozen + (("\n\nYOUR WORK THIS ROUND\n" + "\n".join(own)) if own else "")

    def read_evidence(evidence_ids: EvidenceIds) -> str:
        """The full text of evidence items (view_state shows only an excerpt)."""
        return assessment.read_evidence(st, evidence_ids[:8])

    def submit_findings(answer: Annotated[str, Field(description="Direct answer to the question you were asked")],
                        reasoning: Annotated[str, Field(description="How the evidence leads to the answer")],
                        verification: Annotated[str, Field(description="What you checked and how; what you could not check")],
                        evidence_refs: EvidenceIds) -> str:
        """Finish your task: submit an INFORM answering the request. Call this exactly once, last."""
        lg._check_evidence(evidence_refs, usable_only=False) if evidence_refs else None
        inform = _validated(Inform, sender=agent, recipient="orchestrator", incident_id=st.incident.id,
                            round=max(st.round, 1), answer=answer, reasoning=reasoning, verification=verification,
                            evidence_refs=evidence_refs)
        ctx.submissions[ctx.task_for(agent)] = inform
        bus.emit(EventType.A2A_MESSAGE, agent=agent, direction="reply", intent=inform.model_dump(mode="json"))
        return "submitted"

    def submit_ranking(note: Annotated[str, Field(description="One or two sentences on the ranking")],
                       falsifier: Annotated[str, Field(description="The observation that would refute the leading "
                                                                   "hypothesis")] = "",
                       next_test: Annotated[str, Field(description="The single test that best separates the leader "
                                                                   "from its strongest rival, or 'none' if settled")] = "") -> str:
        """Finish your task: commit to the leading theory (ranked by computed probability), name what would refute it
        and the next discriminating test. Call once, last."""
        payload = assessment.scores_payload(st)
        ranked = [r["id"] for r in payload["rows"]]
        if not ranked:
            raise GateError("No hypotheses exist yet; propose at least two competing hypotheses first.")
        if st.round >= 1 and ranked and len(falsifier.strip()) < 10:
            raise GateError("State the falsifier: the observation that would refute the leading hypothesis.")
        msg = _validated(ProposeHypotheses, sender=agent, recipient="critic", incident_id=st.incident.id,
                         round=max(st.round, 1), ranked=ranked, untested_competitors=payload["untested"], note=note,
                         leader=ranked[0], falsifier=falsifier.strip(), next_test=next_test.strip())
        ctx.submissions[ctx.task_for(agent)] = msg
        bus.emit(EventType.A2A_MESSAGE, agent=agent, direction="reply", intent=msg.model_dump(mode="json"))
        return "submitted"

    def submit_verdict(decision: Literal["approve", "challenge", "no_incident", "insufficient"],
                       target: Annotated[str, Field(description="Hypothesis id the verdict is about")],
                       failed_check: Annotated[Literal["mechanism", "timing", "rival", "contradiction", "origin",
                                                       "effect_size"] | None,
                                               Field(description="For challenge: the one verification check that fails")] = None,
                       evidence_ids: Annotated[list[str], Field(description="For challenge: evidence showing the "
                                                                            "check fails")] = [],  # noqa: B006
                       missing: Annotated[list[str], Field(description='For insufficient: "<data tool>: what" for a tool '
                                                                   'that failed or returned no data, or "none_available: '
                                                                   'what" for data no connector offers')] = [],  # noqa: B006
                       gap: Annotated[str | None, Field(description="For challenge: what is missing or wrong")] = None,
                       question: Annotated[str | None, Field(description="For challenge: the one concrete question to answer next")] = None,
                       refutes_if: Annotated[str | None, Field(description="For challenge: which answer would refute which hypothesis")] = None,
                       ask: Annotated[Literal["observability", "change", "reconciler"] | None,
                                      Field(description="For challenge: which agent should answer")] = None) -> str:
        """Finish your task. Verify the leading hypothesis: approve it when the checks hold; challenge only on one
        failed check, with evidence and one test; conclude no_incident if nothing is broken; or declare the evidence
        insufficient (ends the investigation as inconclusive). Call once, last."""
        from incident_investigator.application import recheck  # local: recheck imports this module

        common = dict(sender=agent, recipient="orchestrator", incident_id=st.incident.id, round=max(st.round, 1))
        final_round = st.round >= st.caps.rounds and not ctx.extension_available
        # Key evidence that did not reproduce on re-run (or could not be re-run) leaves the verifier a way out.
        recheck_failed = recheck.failed(ctx, target)
        if decision == "insufficient":
            if not missing:
                raise GateError("List the missing evidence that would decide it.")
            check_missing(ctx, missing)
            computed = assessment.check(st).checks
            if final_round and all(v for k, v in computed.items() if k != "critic_approved") and not recheck_failed \
                    and (failed_check not in ("rival", "origin") or not evidence_ids):
                raise GateError("The computed checks pass. Approve, or name a rival/origin failed_check with evidence.")
            msg = _validated(Refuse, performative="FAILURE", reason="evidence insufficient to conclude",
                             partial="; ".join(missing), **common)
            ctx.submissions[ctx.task_for(agent)] = msg
            bus.emit(EventType.CRITIC_VERDICT, agent=agent, decision=decision, intent=msg.model_dump(mode="json"))
            return "submitted"
        if decision == "challenge":
            computed = assessment.check(st).checks
            gate_passes = all(v for k, v in computed.items() if k != "critic_approved")
            if final_round:
                raise GateError("This is the final round: approve, declare no_incident, or declare the evidence "
                                "insufficient. A challenge can no longer be answered.")
            if failed_check is None or not evidence_ids:
                raise GateError("A challenge must name the failed check and cite the evidence showing it fails.")
            lg._check_evidence(evidence_ids, usable_only=False)
            if gate_passes and failed_check not in ("rival", "origin") and not recheck_failed:
                raise GateError("The computed checks pass. Approve, unless you can name a rival hypothesis or a "
                                "different origin service that the evidence supports (failed_check rival/origin).")
            asked = {q.strip().lower() for q in ctx.challenge_questions}
            if question and question.strip().lower() in asked:
                raise GateError("This question was already asked in an earlier round; decide on the evidence instead.")
            ctx.challenge_questions.append(question or "")
        if decision == "no_incident":
            board = assessment.board(st)
            # Expected demand is not a fault: a demand_change leader may still be judged "nothing is broken".
            leader = st.board.hypotheses.get(board.top.hypothesis_id) if board.top is not None else None
            benign = leader is not None and leader.category == FaultCategory.DEMAND_CHANGE
            if board.top is not None and board.top.probability >= 0.6 and not benign:
                raise GateError(f"Cannot conclude no incident: {board.top.hypothesis_id} is at "
                                f"P={board.top.probability:.2f}. Approve or challenge it instead.")
            if not gap or len(gap.strip()) < 15:
                raise GateError("Give the reason the system behaved as expected in gap.")
            msg = _validated(Approve, target="no_incident", checks={"no_incident": True, "reason": gap.strip()}, **common)
            ctx.submissions[ctx.task_for(agent)] = msg
            bus.emit(EventType.CRITIC_VERDICT, agent=agent, decision=decision, intent=msg.model_dump(mode="json"))
            return "submitted"
        if decision == "approve":
            checks = assessment.check(st).checks | {"critic_approved": True}
            failing = [k for k, v in checks.items() if not v]
            if failing:
                raise GateError(f"Cannot approve: these checks fail: {', '.join(failing)}. Challenge instead.")
            if (blocked := recheck.approval_block(ctx, target)):
                raise GateError(f"Cannot approve: {blocked} Challenge for a fresh query of that source, or declare "
                                f"the evidence insufficient naming it.")
            msg = _validated(Approve, target=target, checks=checks, **common)
        else:
            if ask is None:
                raise GateError("A challenge must say which agent should answer (ask).")
            msg = _validated(Challenge, target=target, gap=gap or "", question=question or "",
                             refutes_if=refutes_if or "", **common)
            msg = msg.model_copy(update={"recipient": ask})
        ctx.submissions[ctx.task_for(agent)] = msg
        bus.emit(EventType.CRITIC_VERDICT, agent=agent, decision=decision, intent=msg.model_dump(mode="json"))
        return "submitted"

    def submit_report(summary: Annotated[str, Field(description="Two or three sentences for an on-call engineer")],
                      verdict: Literal["conclusive", "inconclusive", "no_incident"],
                      causal_chain: Annotated[list[str], Field(description="Cause to effect, one step per item")] = [],  # noqa: B006
                      actions: list[ActionInput] = [],  # noqa: B006
                      missing_evidence: Annotated[list[str], Field(description='Required if inconclusive: "<data tool>: what" '
                                                                           'for a tool that failed or returned no data, or '
                                                                           '"none_available: what"')] = [],  # noqa: B006
                      ruled_out: Annotated[list[str], Field(description="Explanations ruled out, with why")] = [],  # noqa: B006
                      not_checked: Annotated[list[str], Field(description="Things you could not check")] = [],  # noqa: B006
                      lessons: Annotated[list[LessonInput], Field(description="Up to 3 reusable notes for future "
                                                                              "investigations of these services")] = []) -> str:  # noqa: B006
        """Finish the investigation: submit the report narrative. Hypotheses, facts and probabilities are taken from
        the shared state automatically. Call once, last."""
        try:
            actions = [ActionInput.model_validate(a) for a in actions]
        except ValidationError as exc:
            raise GateError(f"Action rejected: {exc.errors()[0]['loc']}: {exc.errors()[0]['msg']}") from exc
        try:
            lessons = [LessonInput.model_validate(l) for l in lessons][:3]
        except ValidationError as exc:
            raise GateError(f"Lesson rejected: {exc.errors()[0]['loc']}: {exc.errors()[0]['msg']}") from exc
        unknown_services = [l.service for l in lessons if st.known_services and l.service not in st.known_services]
        if unknown_services:
            raise GateError(f"Lessons name unknown services: {', '.join(unknown_services)}.")
        if verdict == "inconclusive" and not missing_evidence:
            raise GateError("An inconclusive report must list the missing evidence that would decide it.")
        if verdict == "inconclusive" and all(v for k, v in assessment.check(st).checks.items() if k != "critic_approved"):
            # Under-claiming faces the same rule as the verifier's "insufficient": name a source that really failed.
            check_missing(ctx, missing_evidence)
        if verdict == "conclusive" and not causal_chain:
            raise GateError("A conclusive report needs a causal chain from root cause to symptom.")
        for a in actions:
            unknown = [f for f in a.fact_ids if f not in lg.facts]
            if unknown:
                raise GateError(f"Action cites unknown facts: {', '.join(unknown)}.")
        ctx.submissions[ctx.task_for(agent)] = {
            "summary": summary, "verdict": verdict, "causal_chain": causal_chain,
            "actions": [a.model_dump() for a in actions], "missing_evidence": missing_evidence,
            "ruled_out": ruled_out, "not_checked": not_checked, "lessons": [l.model_dump() for l in lessons],
        }
        return "submitted"

    def submit_plan(requests: Annotated[list[PlannedRequest], Field(description="At most one per specialist")]) -> str:
        """Finish planning: submit this round's requests. They run in parallel. Call once, last."""
        try:
            requests = [PlannedRequest.model_validate(r) for r in requests]
        except ValidationError as exc:
            raise GateError(f"Plan rejected: {exc.errors()[0]['loc']}: {exc.errors()[0]['msg']}") from exc
        asks = [r.ask for r in requests]
        if not requests:
            raise GateError("A plan needs at least one request.")
        if len(asks) != len(set(asks)):
            raise GateError("At most one request per specialist per round; merge related questions.")
        known = set(st.board.hypotheses) | {"survey"}
        unknown = sorted({d for r in requests for d in r.discriminates} - known)
        if unknown:
            raise GateError(f"Unknown hypothesis ids in discriminates: {', '.join(unknown)}. Known: "
                            f"{', '.join(sorted(known))}.")
        ctx.submissions[ctx.task_for(agent)] = [r.model_dump() for r in requests]
        return "submitted"

    available = {f.__name__: f for f in (
        record_fact, record_inference, record_assumption, flag_contradiction, resolve_contradiction, add_open_question,
        propose_hypothesis, label_evidence, set_hypothesis_status, view_state, read_evidence, submit_findings, submit_ranking,
        submit_verdict, submit_report, submit_plan)}
    unknown = allowed - set(available)
    if unknown:
        raise ValueError(f"unknown state tools: {unknown}")
    return [available[name] for name in available if name in allowed]


def _validated(model: type[BaseModel], **fields: Any) -> Any:
    try:
        return model(**fields)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise GateError(f"Message rejected by the intent schema: {problems}") from exc
