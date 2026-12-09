# Architecture

Every diagram is also a standalone SVG in `docs/diagrams/`: `system.svg`, `phases.svg`, `round-sequence.svg`,
`hybrid.svg`, `scale-out.svg` (the five below), plus `investigation-flow.svg` and `four-setups.svg` (the overview
and the four evaluated setups).

## Packages: core and experiments

The package is a lightweight core plus an `experiments` subpackage with optional dependencies.

| | Core (`pip install incident-investigator`) | Experiments (`[experiments]` extra) |
|---|---|---|
| Systems | `single-verified` (default): the single investigator plus an independent verifier; `single-agent`: the same investigator without it | `multi-agent` (the A2A team below), `team-fork` (the same team, every role a fork of one shared history), `hybrid`, `fork`, `fork-checkpoint` |
| Code | `domain/`, `application/` (investigator loop `baseline.py`, verifier tool and runner `verification.py`, evidence re-check `recheck.py`, assessment, tools, middleware, report building, the in-process agent runtime `agents/runtime.py`), `infrastructure/` (connectors, simulated and live MCP sources, LLM client, run store, knowledge base), `simulation/`, `evaluation/`, `interface/`, the SDK (`sdk.py`) | `experiments/`: `orchestrator.py`, `roster.py` (the team's roles), `runtime.py` (A2A transport), `a2a_host.py`, `team_fork.py`, `hybrid.py`, `fork.py` |
| Agent transport | The verifier is a separate MAF agent called in process | Every team role is an A2A 1.0 server, called over an in-process ASGI transport |

Both transports share one runtime (`application/agents/runtime.py`): the A2A runtime overrides only how an agent is
reached and how one intent is sent, so retries, the nudge and the events are the same code. The in-process call does
what the A2A executor does with a message (the intent is rendered as the agent's one user message, in a fresh
session; an agent error becomes a failed task), and the model receives byte-identical requests either way:
`tests/application/test_behaviour_parity.py` replays scripted runs of all five systems against request fingerprints
and output digests recorded before the split. `application/systems.runner_for` loads an experiment only when it is
asked for, and without the extra it says which extra to install.

Other extras: `otel` (agent traces to `runs/traces.jsonl`), `kubernetes` (the live Kubernetes credential check) and
`server` (both; what the Docker image installs, with `experiments`). The Python SDK is described in
[SDK.md](./SDK.md).

The diagrams below show the multi-agent system, the first design, now an experiment.

## Planes

```mermaid
flowchart LR
  subgraph Intake["Intake + triage"]
    I[Incident: alerts, reports, error signature]
  end
  subgraph Agents["Agent plane (each agent is an A2A 1.0 server)"]
    O[Orchestrator<br/>plans each round]
    OB[Observability]
    CH[Change & deps]
    RC[Reconciler]
    RS[Reasoning]
    CR[Verifier]
    RP[Reporter]
  end
  subgraph Control["Orchestration (deterministic control loop)"]
    L[Phases · task DAG · budgets · termination · recovery]
  end
  subgraph State["State + memory"]
    S[(Investigation graph:<br/>evidence · facts · inferences · assumptions ·<br/>contradictions · hypotheses · labels · tasks)]
  end
  subgraph Data["Data plane (categorised connectors)"]
    D1[observability/metrics · logs · traces]
    D2[change/deploys · config · flags]
    D3[work/issues · knowledge/incidents · knowledge/context]
    D4[external/web: Firecrawl MCP, gated]
  end
  subgraph Report["Reporting"]
    SL[Slack]
  end
  subgraph Eval["Evaluation (behind a wall)"]
    GT[(Ground truth)]
    G[Grader + runner]
  end
  I --> L
  L <--> O
  L -- "A2A intents" --> OB & CH & RC & RS & CR & RP
  OB & CH & RC -- "tool calls" --> D1 & D2 & D3 & D4
  OB & CH & RC & RS & CR & RP -- "state tools (gated)" --> S
  RP --> SL
  G -- "reads final report + run log only" --> S
  GT --> G
```

- **Data plane.** Each connector is real client code for a vendor API: Prometheus, Loki, GitHub and Slack are
  wire-faithful. In tests and evaluation they talk to synthetic upstreams that serve a scenario "world" and
  inject faults at the HTTP layer: timeouts, 429s, 5xx, partial results and no data. Every result is a
  `ToolResult` with a status, a completeness and a content-derived evidence id. Retries come from `tenacity`,
  a circuit breaker per source from `purgatory`, and a per-incident cache stops agents repeating each other's calls.
- **System context** (topology, owners, SLOs, baselines, runbooks) is consumed as a snapshot assumed to be
  current. A knowledge-sync integration that keeps it fresh is designed but not built.
- **State + memory** is one shared object per run: the ledger, the hypothesis board and the task DAG. It is
  snapshotted to `state.json` and rebuilt from `events.jsonl` for replay.
- **Observability of our own agents:** MAF emits OpenTelemetry GenAI spans (`invoke_agent`, `chat`,
  `execute_tool`) to `runs/traces.jsonl`. The typed event stream drives the console and the metrics.
- **Evaluation** owns the answer sheets. Only `evaluation/grader.py` may read `data/ground_truth/`; tests enforce it.

## How the agents coordinate

Coordination combines three mechanisms:

1. **A shared blackboard.** Agents never pass findings around as prose. They write typed entries through state
   tools: facts (which must cite evidence), inferences (which must cite facts), assumptions (which must say how to
   verify them), contradictions and their resolutions, hypotheses and evidence labels. Every agent reads the same
   state through `view_state`.
2. **Typed A2A messages with explicit intent.** Each message carries one performative (`REQUEST_EVIDENCE`,
   `INFORM`, `PROPOSE_HYPOTHESES`, `CHALLENGE`, `APPROVE`, `QUERY`, `REFUSE`/`FAILURE`) and that performative's
   required fields, for example a concrete question, the hypotheses it discriminates, done criteria and a budget.
   This is a declared A2A extension. A message without them is rejected by the receiving agent's server before
   the model runs.
3. **A deterministic control loop.** The orchestrator *agent* writes each round's plan; the loop owns phases,
   parallelism, budgets, termination and recovery.

```mermaid
stateDiagram-v2
  [*] --> Triage
  Triage --> Hypothesize: error signature present
  Triage --> Plan: symptom only (survey first)
  Hypothesize --> Plan
  Plan --> Dispatch: one request per specialist
  Dispatch --> Reconcile: contradictions open
  Dispatch --> Reason
  Reconcile --> Reason
  Reason --> Critique
  Critique --> Plan: CHALLENGE (targeted question)
  Critique --> Report: APPROVE and checks pass
  Critique --> Report: no incident
  Critique --> Report: cap reached (inconclusive)
  Report --> [*]
```

One round, in messages:

```mermaid
sequenceDiagram
  participant L as Control loop
  participant O as Orchestrator agent
  participant OB as Observability
  participant CH as Change & deps
  participant RC as Reconciler
  participant RS as Reasoning
  participant CR as Verifier
  L->>O: REQUEST_EVIDENCE (plan round n)
  O-->>L: submit_plan (≤1 request per specialist)
  par parallel, each sees the state frozen at dispatch
    L->>OB: REQUEST_EVIDENCE (question, discriminates, done criteria, budget)
    OB-->>L: INFORM (answer, reasoning, verification, evidence ids)
  and
    L->>CH: REQUEST_EVIDENCE
    CH-->>L: INFORM
  end
  opt open contradictions
    L->>RC: REQUEST_EVIDENCE (resolve C-…)
    RC-->>L: INFORM (explained / one side wins / both true / unresolved)
  end
  L->>RS: REQUEST_EVIDENCE (propose, label, rank)
  RS-->>L: PROPOSE_HYPOTHESES (ranked by computed P)
  L->>CR: PROPOSE_HYPOTHESES
  CR-->>L: APPROVE | CHALLENGE | no_incident
```

### Who does what

| Agent | Reads | Writes | Decides |
|---|---|---|---|
| Orchestrator | state | the round's plan | which questions to ask; discriminating tests first, cheapest likely causes first |
| Observability | metrics, logs, traces, baselines, gated web search | facts, contradictions, assumptions | what the system's behaviour shows |
| Change & deps | deploys and rollout timelines, diffs, flags, topology, tickets, past incidents | facts, contradictions, assumptions | what changed and how services depend on each other |
| Reconciler | everything | resolutions, facts | why evidence that looks irreconcilable disagrees: event semantics, clock skew, windows, sampling, staleness, scope |
| Reasoning | state | hypotheses, evidence labels, inferences | competing explanations and how each piece of evidence bears on them |
| Verifier (`critic` role) | state | verdict | verifies the leader by default; approves, challenges on one named failed check with evidence, declares the evidence insufficient, or finds nothing broken (D-38) |
| Reporter | state | facts, assumptions, the report narrative | what the on-call engineer needs to read and do |

### Confidence

The model labels (evidence, hypothesis) pairs with a relation, directness and strength. The rest is fixed code:

```
w(e,h) = sign · directness · strength · reliability(source) · completeness
S(h)   = prior(category family) + Σ 0.5^rank · w(e,h)     rank within (h, source kind, direction)
P(h)   = exp(S(h)) / (Σ exp(S(j)) + exp(0.5))              0.5 = "none of the above"
```

A run is **conclusive** only when the top P ≥ 0.60, its margin over the runner-up (or "unexplained") is ≥ 0.25,
no blocking contradiction is open, no rival with P ≥ 5% lacks direct evidence, and the verifier approves. Otherwise
the report is inconclusive and must say which evidence would decide it.

### Reliability

| Concern | Mechanism |
|---|---|
| Parallel work | Independent requests run concurrently (`asyncio.gather` over A2A calls); one task per agent at a time |
| Bounded retries | Connectors: 3 attempts with backoff. Gate refusals: 2 retries, then "move on", then the agent's loop ends |
| Execution limits | Per run: rounds, tool calls, tokens, wall time. Per task: the request's tool budget. Per agent: MAF's function-call cap with an early warning |
| Termination | Approval with passing checks, a no-incident verdict, or any cap; a cap stops new rounds but never interrupts a round's assessment |
| Tool failures | Typed statuses (OK, PARTIAL, NO_DATA, ERROR); partial evidence weighs 0.6; circuit breakers per source; failures are recorded, never raised to agents |
| Agent failures | A failed agent task (A2A or in process) is retried once; a task that ends without submitting gets one nudge; a second failure is recorded and the loop continues; the run always ends in a report |
| Provider quirks | Leaked DeepSeek tool-call markup is converted back into function calls by a chat middleware |
| Reproducibility | Content-derived ids, frozen views in parallel rounds and record/replay of every LLM and web response |

### Single-verified (the default)

The single-agent investigator below, plus one tool, `verify`: the queries behind the leader's strongest evidence are
re-run (`recheck.py`), and an independent verifier (the critic role: its own instructions and context, called in
process) approves, challenges with one test, judges that nothing is broken, or declares the evidence insufficient.
Only its approval allows a conclusive report; at most 3 verifications per run. Code: `application/verification.py`.

### Single-agent baseline

One MAF agent with the same data tools, state tools, evidence gate, confidence function, report tool, budgets
and fault seeds, but no orchestrator, specialists, reconciler, critic or A2A. The comparison therefore isolates
the effect of collaboration.

### Hybrid: one context, scoped workers, independent verifier

Added after the evaluation showed no gain from splitting the investigation across peers (see
[EVAL_RESULTS.md](./EVAL_RESULTS.md#round-2-tuning-and-a-third-system)). The baseline's agent keeps the whole
investigation in one context and gets two extra tools:

```mermaid
flowchart LR
    I["Investigator<br/>(all connectors, full timeline,<br/>hypothesis board)"]
    W1["observability worker<br/>(A2A)"]
    W2["change worker<br/>(A2A)"]
    V["verifier<br/>(A2A)"]
    G{{"evidence gate +<br/>computed confidence"}}
    I -- "delegate: scoped question" --> W1
    I -- "delegate: scoped question" --> W2
    W1 -- "compressed answer + evidence ids" --> I
    W2 -- "compressed answer + evidence ids" --> I
    I -- "verify (max 3)" --> V
    V -- "approve / challenge / insufficient / no_incident" --> I
    I -- "all writes" --> G
```

- `delegate` sends a self-contained question to a worker. The worker is the same A2A agent the multi-agent system
  uses, with 8 data queries. Workers dig; they never hold the theory.
- `verify` runs the same verifier and gate rules as the multi-agent system. Only its approval allows a conclusive
  report.
- Run it with `--system hybrid` (needs the `experiments` extra). Code: `experiments/hybrid.py`; the shared loop is
  `baseline.run_investigator` and the `verify` tool is `application/verification.py`.

## Knowledge base

A document store in the MongoDB idiom (`infrastructure/knowledge/store.py`), stubbed as one JSON file per
collection with file locks. It can be replaced by `pymongo`, a light Postgres table or a hosted memory service
without touching agents.

| Collection | Holds | Written by | Read through |
|---|---|---|---|
| `services` | owner, tier, repo, dependencies, baselines, SLO, runbook | knowledge sync (stub: the scenario's system context) | `get_topology`, `get_baselines` |
| `investigations` | symptoms, root cause, key facts, actions, status (`known_cause` / `open` / `historical`) | each finished run (only critic-approved conclusive runs become `known_cause`) | `similar_incidents` |
| `lessons` | short reusable notes per service | the reporter, via `submit_report` | `similar_incidents` |

Containment: with `KB_DIR` unset, and always during evaluation, each run gets its own read-only copy seeded from
its scenario, so one scored run can never learn another's answer. History stays a hint (reliability 0.4) whatever
its source.

## Scaling to many replicas

```mermaid
flowchart LR
  subgraph API["Console replicas (stateless)"]
    C1[console] --- C2[console]
  end
  Q[(Run queue<br/>leases)]
  subgraph Workers["Worker replicas"]
    W1[worker] --- W2[worker] --- W3[worker]
  end
  S[(Run store<br/>events · checkpoints · reports)]
  KB[(Knowledge base)]
  subgraph AgentPool["Agent services (A2A over HTTP, optional)"]
    A1[observability] --- A2[change] --- A3[reasoning] --- A4[critic]
  end
  C1 -- enqueue --> Q
  W1 & W2 & W3 -- "claim / renew / complete" --> Q
  W1 & W2 & W3 -- "append events, checkpoint each round" --> S
  W1 & W2 & W3 <--> KB
  W1 & W2 & W3 -. "A2A intents" .-> AgentPool
  C1 & C2 -- "tail events (SSE)" --> S
```

**Built (single host, file-backed stubs):**
- **One owner per run.** The orchestrator loop is stateful, so a run is leased by exactly one worker at a time
  (`infrastructure/queue.py`). Leases are renewed every third of their length, and a worker that loses its lease stops
  reporting completion.
- **Checkpoint and resume.** At every round boundary the shared state (ledger, hypotheses, labels, tasks, budgets)
  and the orchestrator's pending challenge are saved atomically. If a worker dies, the lease expires and the next
  claim resumes the run at the next round. Every id is content-derived, so re-running a round rewrites the same
  evidence and facts instead of duplicating them. Event numbering continues across workers.
- **Stateless consoles.** The console tails `events.jsonl` for runs owned by other processes, so any number of
  console replicas can serve the same runs.
- **Commands:** `investigator enqueue <scenarios…>` and `investigator worker [--forever]`. Run as many workers as
  needed.

**Designed, not built:**
| Concern | Production choice | Why it is easy here |
|---|---|---|
| Queue across hosts | Redis streams with consumer groups, SQS with visibility timeouts, or Postgres `FOR UPDATE SKIP LOCKED` | The same five queue methods (enqueue, claim, renew, complete, fail) |
| Run store across hosts | Object storage for logs and reports, plus a document store for checkpoints | Checkpoints are one JSON document per run |
| Live events across hosts | Redis pub/sub or NATS, with the log as the durable copy | Consoles already read an append-only stream |
| Agents as separate services | Each A2A server deployed and scaled on its own; workers call them over HTTP | Agents already speak A2A 1.0; only the transport changes from in-process ASGI to URLs |
| Shared circuit breakers | `purgatory`'s Redis backend | Breakers are already keyed by source |
| Provider rate limits | A token bucket per LLM provider shared by all workers | All model calls go through one client factory |
| Knowledge base | MongoDB (`pymongo` async) with a `$text` or vector index | The store contract is already Mongo-shaped |

Limitations of the stubs: file locks only coordinate processes on one host, and fault-injection counters in the
synthetic upstreams restart when a run resumes.
