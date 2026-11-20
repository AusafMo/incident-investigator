# Architecture

The animated version of this document is [`blueprint.html`](./blueprint.html): open it in a browser and press
play to watch an investigation move through the system step by step.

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
    CR[Critic]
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
  participant CR as Critic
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
| Critic | state | verdict | whether the conclusion holds, what single question would change it, or that nothing is broken |
| Reporter | state | facts, assumptions, the report narrative | what the on-call engineer needs to read and do |

### Confidence

The model labels (evidence, hypothesis) pairs with a relation, directness and strength. The rest is fixed code:

```
w(e,h) = sign · directness · strength · reliability(source) · completeness
S(h)   = prior(category family) + Σ 0.5^rank · w(e,h)     rank within (h, source kind, direction)
P(h)   = exp(S(h)) / (Σ exp(S(j)) + exp(0.5))              0.5 = "none of the above"
```

A run is **conclusive** only when the top P ≥ 0.60, its margin over the runner-up (or "unexplained") is ≥ 0.25,
no blocking contradiction is open, no rival with P ≥ 5% lacks direct evidence, and the critic approves. Otherwise
the report is inconclusive and must say which evidence would decide it.

### Reliability

| Concern | Mechanism |
|---|---|
| Parallel work | Independent requests run concurrently (`asyncio.gather` over A2A calls); one task per agent at a time |
| Bounded retries | Connectors: 3 attempts with backoff. Gate refusals: 2 retries, then "move on", then the agent's loop ends |
| Execution limits | Per run: rounds, tool calls, tokens, wall time. Per task: the request's tool budget. Per agent: MAF's function-call cap with an early warning |
| Termination | Approval with passing checks, a no-incident verdict, or any cap; a cap stops new rounds but never interrupts a round's assessment |
| Tool failures | Typed statuses (OK, PARTIAL, NO_DATA, ERROR); partial evidence weighs 0.6; circuit breakers per source; failures are recorded, never raised to agents |
| Agent failures | A failed A2A task is retried once; a task that ends without submitting gets one nudge; a second failure is recorded and the loop continues; the run always ends in a report |
| Provider quirks | Leaked DeepSeek tool-call markup is converted back into function calls by a chat middleware |
| Reproducibility | Content-derived ids, frozen views in parallel rounds and record/replay of every LLM and web response |

### Single-agent baseline

One MAF agent with the same data tools, state tools, evidence gate, confidence function, report tool, budgets
and fault seeds, but no orchestrator, specialists, reconciler, critic or A2A. The comparison therefore isolates
the effect of collaboration.
