# Decision log

Decisions made during implementation without an explicit approval, beyond what
[`IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) already records. Each entry says what was decided, why, and
what it costs. Newest last.

## Data plane

| # | Decision | Why | Cost / alternative |
|---|---|---|---|
| D-01 | Simulated timeouts are real delays (held past the client timeout, then 504) rather than instant errors. | The connector's own timeout and `tenacity` retry path is what gets exercised. | Slower fault scenarios (about 2.5 s per timed-out attempt). |
| D-02 | Faults are deterministic rules ("first N matching requests" or "always"), not random. | A scenario fails the same way on every run, so runs are comparable and replayable. | Less realistic than random failure rates. |
| D-03 | Retries: 3 attempts, exponential backoff 50–400 ms. Circuit breaker per source kind: opens after 3 failed attempts, half-opens after 30 s. | Short enough for interactive runs; per-source breakers keep one broken backend from hiding the rest. | Tuned for the simulation, not production traffic. |
| D-04 | Slack uses `slack_sdk`'s synchronous `WebClient` in a worker thread. The synthetic Slack is served on a local port for each run. | The async client needs `aiohttp`; the official client is still used, with no extra dependency. | A local socket per run. |
| D-05 | Metric discovery (`list_metrics`) returns names only and cannot be cited. | The critic caught the reasoning agent citing a list of metric names as proof. | None. |
| D-06 | Deployment summaries include the previous version and full dates on every timestamp. | Without dates, a deploy from two days earlier read as "09:40 today" and misled agents. Without the previous version, agents could not diff. | Slightly longer summaries. |
| D-07 | Web results are recorded and replayed by the web connector itself, keyed on the query, rather than in function middleware. | Simpler and covers every caller. | Diverges from the plan's wording; same behaviour. |

## Agents and orchestration

| # | Decision | Why | Cost / alternative |
|---|---|---|---|
| D-08 | The control loop is deterministic code. The orchestrator *agent* writes each round's plan, and a fixed fallback plan is used if it fails. | Budgets, termination and recovery must not depend on a model. | Planning quality depends on one LLM call per round. |
| D-09 | Hypothesis-first mode starts round 1 with the reasoning agent proposing initial hypotheses before planning. | Planning needs something to discriminate between. | One extra model call. |
| D-10 | One task per agent at a time (a lock per agent). | Keeps "the task this agent is working on" well defined for its tools and budgets. | No intra-agent parallelism. |
| D-11 | Specialists in a parallel round see the state frozen at dispatch time, plus their own writes. | Prompts must not depend on which peer finishes first, or offline replay breaks. | Specialists don't see a peer's live findings mid-round (they do next round). |
| D-12 | Evidence labelling is one batched `label_evidence` call. | Per-label calls cost 18 model calls and about 100k tokens per pass in the first live run. | A malformed item is refused individually inside the batch. |
| D-13 | Every tool's error detail reaches the model (`include_detailed_errors=True`). | MAF hides it by default, so the model never learned why an evidence id was refused. | Error text is shown to the model (it is data we generate). |
| D-14 | Gate refusals: up to 2 retries per tool per task, then a "move on" result, then the agent's loop is ended (`MiddlewareTermination`). | A scripted test looped 12 times ignoring the instruction to move on. | A stubborn agent loses that task. |
| D-15 | Per-agent call caps raised (specialists 24, reconciler 20, reasoning 30, critic 8, reporter 24), with a "N calls left, submit now" note in the last 3 results. | Live runs hit the cap before agents submitted. | More tokens per task. |
| D-16 | An agent that ends without its submit tool gets one nudge: a fresh request to read the shared state and submit. | Generic recovery from any cause (cap, model drift). | One extra call when it fires. |
| D-17 | DeepSeek tool calls that leak as raw `DSML` markup in message text are converted back into function calls by a chat middleware. | 25 of 98 live tasks failed this way; no official provider or library fix exists. | Model-specific adapter to maintain; it parses only complete invocations. |
| D-18 | A hypothesis must name a service from the system-context catalogue. | The model invented "payments-service DB configuration" as a service. | Requires the catalogue (assumed current). |
| D-19 | The root-cause service is where the cause originates, not where the symptom shows. Stated in the reasoning prompt and checked by the critic. | dev-02 repeatedly blamed the ETL that skipped rows instead of the service whose schema change caused it. | A prompt rule, not a guarantee. |
| D-20 | The critic is told to be proportionate and is shown "round N of M". | It kept challenging conclusions already resting on direct evidence until the budget ran out. | A risk of approving too early, still gated by the computed checks. |
| D-21 | The reasoning agent keeps 2–4 active hypotheses, labels evidence against rivals as well as for its favourite, and merges duplicates instead of restating. | Live runs produced 6–8 hypotheses, near-duplicates, and no contradicting labels. | None. |
| D-22 | `view_state` shows a 4-line excerpt of each evidence item, and `read_evidence` gives the full text. | With first lines only, the config diff showed as "2 commits, 2 files changed" and the actual change was never seen. | More tokens per state view. |

## Confidence, budgets and reporting

| # | Decision | Why | Cost / alternative |
|---|---|---|---|
| D-23 | An "untested competitor" (which blocks a conclusive verdict) is an active rival with P ≥ 5% and no direct evidence. | The strict rule blocked approval forever on low-probability hypotheses that only ever get correlated evidence. | A 5% rival without direct evidence no longer blocks. |
| D-24 | Same-source diminishing returns: within one hypothesis, source kind and direction, the k-th strongest weight counts 0.5^k. | One fact seen through several metrics or log lines saturated P at 1.00. Blueprint numbers moved from 0.83 / 0.94 to 0.79 / 0.92; page and tests updated. | Fixed before any scored run (development scenarios only). |
| D-25 | The token cap counts cached tokens too and was raised from 150k to 800k. | A three-round investigation uses roughly 300–800k tokens, most of them cached. | Generous; the eval reports cached and uncached separately. |
| D-26 | A cap stops new rounds; it never interrupts a round's assessment. Data tools stop at the cap, but reasoning and critique still run. | The first version stopped right after gathering the evidence the critic had asked for, without assessing it. | Can overshoot the token cap by one round's assessment. |
| D-27 | The root cause is the leading hypothesis's (service, category). The reporter writes the narrative but cannot name a different cause. | Keeps the report consistent with the computed ranking. | None. |
| D-28 | The baseline's own "conclusive" claim stands in for critic approval; the computed checks still gate it. | The baseline has no critic, but must face the same deterministic gate. | — |

## Evaluation

| # | Decision | Why | Cost / alternative |
|---|---|---|---|
| D-29 | Scores: 1.0 MATCH, 0.5 PARTIAL, 0 MISMATCH. Inconclusive scenarios pass only if the missing evidence is named. Each answer sheet has an `accept` list (equally right) and a `partial` list. | Root causes can legitimately be filed under two services (for example, the changed service or the failing pipeline). | Answer sheets encode judgement calls; they are in `data/ground_truth/` for review. |
| D-30 | Grounding precision also scans free text (summary, causal chain, action rationales) for evidence ids that no tool returned. | The gate already guarantees grounded facts; free text is where an ungrounded citation could still appear. | — |
| D-31 | 8 of the 14 scored scenarios inject tool faults (timeouts, rate limits, 5xx, partial results, no data). | Tool failures are a test category of their own. | — |
| D-32 | The scenario kit clamps generated metric noise at zero. | Noise produced a negative wait time (−22 ms). | — |
| D-33 | The critic can conclude `no_incident` (with a reason; refused while any hypothesis is at P ≥ 0.6). | Found on scored scenario sc-13 in a 4-run smoke batch: the multi-agent loop had no end state for "nothing is broken" while the baseline did. Structural fix (a missing end state), not tuned to the scenario's content. The smoke batch is discarded; the reported eval runs after this fix. | Disclosed because it came from a scored scenario. |
| D-34 | The scored eval runs with thinking enabled (your choice) and per-run caps raised to 1800 s wall time and 1.5M tokens for both systems. | With thinking on, one multi-agent run took over 15 minutes; the default 600 s / 800k caps would have cut runs short systematically. | Prompts were tuned with thinking disabled. |
| D-35 | A turn's tool calls run sequentially, in the order the model issued them (`allow_concurrent_invocation=False`). Replay also accepts any ordering of a turn's trailing tool results. | Found while proving replay: MAF ran a turn's tool calls concurrently, so state writes, `view_state` output and even hypothesis ids depended on timing. The `main` batch was recorded before this fix and replays only partway. | Slower turns when the model issues several data calls at once. A fresh record/replay of sc-01 now reproduces all 18 report fields exactly with no API key (`docs/eval/replay-proof/`). |
| D-36 | Knowledge base: a Mongo-shaped `KnowledgeStore` contract with a JSON-file stub (`services`, `investigations`, `lessons`). Context and history connectors read from it; runs write back only with `KB_DIR` set; evaluation always uses a read-only copy per run. | Approved scope. Read-only in evaluation prevents answer leakage between scored runs. | Keyword (TF-IDF) search in the stub; a real `$text` or vector index comes with Mongo. |
| D-37 | Multi-replica: round-boundary checkpoints, resume on another worker, a file-locked JSON queue with leases, `enqueue`/`worker` commands, and a console that tails run logs from other processes. | Approved scope. Content-derived ids make re-running a round idempotent. | Single host only; multi-host needs Redis, SQS or Postgres behind the same queue methods. Fault-injection counters reset on resume. |

## Tuning after the eval RCA

The first scored eval showed no multi-agent advantage (see `docs/RCA.md`). Two findings drove these changes:
the critic's challenges flipped 2 right answers to wrong for every 9 wrong-to-right, and on ITBench the agents
never queried the fault component because no tool could find it.

| # | Decision | Why | Cost / alternative |
|---|---|---|---|
| D-38 | The critic becomes a verifier. Its default is to approve, and its verdict is structured: one `failed_check` (mechanism, timing, rival, contradiction, origin, effect_size) with cited evidence, one question, one addressee. When the computed checks pass it may challenge only for rival or origin. A repeated question is refused. A challenge in the final round is refused. | 29 of 40 challenges were made when the gate already passed. Letting the gate decide when to stop would have raised the multi-agent mean from 0.79 to 0.88 on conclusive scenarios. | A real rival found late can still be missed when it has no evidence yet. |
| D-39 | The verifier may declare the evidence `insufficient` (a FAILURE performative listing the missing evidence). This ends the run as inconclusive, and the list goes into the report. | Before this, an unanswerable challenge simply ran out the rounds, and the report could not say what was missing. | — |
| D-40 | Budget: tuned, not raised. There are still 3 rounds and 40 tool calls. A 4th round is earned only if the last round made progress (the leader changed, or its P rose by ≥ 0.15) and a challenge is pending. | Round-capped runs scored 0.50, but extra rounds without progress only repeated questions. Tool-capped baseline runs scored 0.82, so the tool cap was not binding. | Stalled investigations stop sooner, which is the intent. |
| D-41 | The reasoning agent must commit: `submit_ranking` needs a falsifier (what would refute the leader) and a `next_test`. From round 2 at most 3 hypotheses may be active; a new one must displace one. | The previous runs widened instead of converging (6–8 hypotheses, open-ended notes). The planner now plans the named test. | A cap can force an early merge; refuting is cheap. |
| D-42 | New tools: `scan_metrics` and `scan_errors` (fleet-wide, ranked by change around a pivot), `find_services` (fuzzy catalogue search), and the Kubernetes tools `describe_object` and `object_changes`. | ITBench: 0 queries to the fault service in 016 and 080, because the agents only queried the services that alerted. A tool should be able to point at the cause even when the alert does not. | More tools in each prompt. Fixtures implement the same Prometheus matchers (`=~`, `!~`). |
| D-43 | Prompts rewritten around incident-response method: change-first triage, RED/USE, Kepner-Tregoe IS/IS-NOT, and hypothetico-deductive falsification. Every role answers decision-first. The single agent gets the same method plus a six-point self-verification before reporting. | Asked for decisive, convergent stances. The baseline under-claimed in the RCA, so it gets the same checks the verifier applies, to keep the comparison fair. | Longer prompts (about 2.5k words in total). |
| D-44 | The ITBench importer now brings in topology edges (parent/child spans across services, and client spans to known hosts), window spans (all errors kept, 1 in 20 OK), and Kubernetes object versions. A Deployment whose pod template changed becomes a rollout with a diff. Scale-ups stay as events, not deploys. | All result-bearing data must be reachable by the agents. Before this there were 22–23 fake deploys per scenario, no traces and an empty topology. | The import streams about 600 MB per scenario. Edges come from traces, not a declared catalogue. |
| D-45 | The category describes what changed, not how it shipped: a config value changed in a release is `config_change`, a migration is `schema_change`, and `bad_deploy` is for code defects or broken rollouts. Stated in the shared `propose_hypothesis` field description, so it applies to both systems. | Dev tuning (dev-01, dev-02): the multi-agent run named the right service and mechanism but filed both under `bad_deploy`, because change-first triage framed them as releases. | — |
