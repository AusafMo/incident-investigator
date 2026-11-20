# Evaluation results

Two rounds. **Round 1** compared the multi-agent system with a single-agent baseline (14 scenarios × 3 repeats).
It found no accuracy gain, and a root-cause analysis ([RCA.md](./RCA.md)) traced the losses to the stop policy
and to handoffs. **Round 2** tuned both systems, added a third system (`hybrid`) to test why, and re-ran
everything once.

**Conclusion of both rounds.** Accuracy is the same within noise for every architecture (0.86–0.89), and collaboration
mainly adds cost. Incident investigation is a cross-source correlation problem: this change, at this time, explains
that error two hops away. That reasoning needs the whole timeline in one context. Splitting it across peers loses
detail at every handoff. Collaboration paid off only as a second look at the conclusion, never as parallel retrieval.
On real ITBench telemetry the single agent was both the most accurate (3/4) and the cheapest.

## Round 1: multi-agent vs single agent (3 repeats)

**Setup**
- **Scenarios:** 14 scored scenarios (`data/scenarios/sc-*`), each run 3 times on each system, giving 84 runs and no crashes.
- **Model:** DeepSeek V4.1 Flash on BytePlus ModelArk, thinking enabled.
- **Caps per run, identical for both systems:** 3 rounds, 40 tool calls, 1.5M tokens, 1800 s.
- **Grading:** deterministic, against answer sheets fixed before the run (`data/ground_truth/`).
- **Raw data:** `docs/eval/main/` (`grades.jsonl`, `summary.json`, `results.md`); full run logs under `runs/main-*`.
- **Baseline:** one agent with the same data tools, state tools, evidence gate, confidence function, report tool,
  budgets and fault seeds, but no orchestrator, specialists, reconciler, critic or A2A
  ([ARCHITECTURE.md](./ARCHITECTURE.md#single-agent-baseline)).

### Headline

| Metric | Multi-agent | Single-agent |
|---|---|---|
| **Root-cause accuracy** (mean score: 1 match, 0.5 partial, 0 miss) | **0.80** | **0.82** |
| Accuracy, median of the 3 repeats per scenario | 0.89 | 0.89 |
| Accuracy per repeat (r1 / r2 / r3) | 0.71 / 0.86 / 0.82 | 0.79 / 0.82 / 0.86 |
| Outcomes (42 runs each) | 23 MATCH, 11 PARTIAL, 2 MISMATCH, 5 PASS, 1 FAIL | 23 MATCH, 13 PARTIAL, 5 PASS, 1 FAIL |
| Causal-chain coverage | 0.75 | 0.80 |
| **Evidence grounding**: share of cited ids a tool actually returned | **1.000** | **1.000** |
| Key-evidence recall | 0.79 | 0.81 |
| Tool calls per run | 29.6 | 32.5 |
| Model calls per run | 83.6 | 24.0 |
| Input tokens per run (cached) | 575k (457k) | 259k (244k) |
| Output tokens per run | 88k | 16k |
| Latency per run | 490 s | 114 s |
| Failed agent tasks per run | 0.02 | 0.00 |

**In one sentence:** on this benchmark the multi-agent system is as accurate as a strong single agent that shares
its scaffolding, not more accurate, and it costs about 4× the latency and 5× the output tokens.

### Per scenario

| Scenario | Expected | Multi-agent | Single-agent |
|---|---|---|---|
| sc-01 bad deploy (control) | bad_deploy on orders-api | MATCH MATCH MATCH | MATCH MATCH MATCH |
| sc-02 config push + decoy deploy | config_change on inventory-svc | MATCH MATCH MATCH | MATCH MATCH MATCH |
| sc-03 feature flag, no deploy | feature_flag on tax-svc | PARTIAL MATCH MATCH | MATCH PARTIAL MATCH |
| sc-04 dependency outage, symptom in caller | dependency_outage on mail-relay | **MATCH MATCH MATCH** | PARTIAL PARTIAL MATCH |
| sc-05 memory vs noisy neighbour | resource_exhaustion on image-resizer | PARTIAL MATCH MATCH | MATCH MATCH MATCH |
| sc-06 quota, ticket blames release | quota_limit on blob-gateway | **MATCH PARTIAL MATCH** | PARTIAL PARTIAL PARTIAL |
| sc-07 certificate expiry reads as 403 | certificate_expiry on bank-connector | PARTIAL PARTIAL MISMATCH | **MATCH PARTIAL MATCH** |
| sc-08 DNS, metrics backend down | dns_failure on internal-dns | **MATCH MATCH MATCH** | PARTIAL MATCH MATCH |
| sc-09 retry storm after rollback | retry_storm on api-gateway | PARTIAL MATCH MATCH | PARTIAL MATCH MATCH |
| sc-10 clock skew, logs contradict | clock_skew on session-svc | MATCH MATCH MATCH | MATCH MATCH MATCH |
| sc-11 silent pipeline stall | data_pipeline_failure on search-indexer | PARTIAL PARTIAL MISMATCH | **PARTIAL MATCH MATCH** |
| sc-12 silent telemetry gap | telemetry_gap on billing-api | PARTIAL PARTIAL PARTIAL | PARTIAL PARTIAL PARTIAL |
| sc-13 false alarm | no incident | FAIL PASS PASS | PASS PASS FAIL |
| sc-14 genuinely inconclusive | inconclusive, names missing evidence | PASS PASS PASS | PASS PASS PASS |

By mean score per scenario, multi-agent is better on 3 (sc-04, sc-06, sc-08), the single agent on 3 (sc-05,
sc-07, sc-11), and they tie on 8.

### What the runs show

1. **Grounding comes from the gate, not from collaboration.** Both systems cite only evidence a tool returned
   (precision 1.000 across 84 runs) because both share the evidence gate. That gate turned out to be the strongest
   design choice. Since the baseline shares it, the comparison isolates collaboration, and collaboration adds no
   grounding on top.
2. **Where multi-agent wins, it wins on scope.** In sc-04 (a mail-relay outage surfacing as sign-up errors), sc-06
   (a write quota behind a misleading ticket) and sc-08 (a DNS record deletion while metrics were down), the
   planner's separate survey of changes and dependencies, and the critic's "is this the origin?" check, pushed the
   investigation past the loudest symptom. The single agent more often named the symptom service or stopped at
   "inconclusive" with the right leader.
3. **Where multi-agent loses, it loses to its critic.**
   - Its 8 runs that ended on the round cap (out of 42) are mostly a correct leading hypothesis the critic never
     approved: sc-11 r3 ended inconclusive with the right family at P = 0.99, and sc-07 r1–r2 led with certificate
     expiry but kept asking for one more confirmation.
   - With thinking enabled, the critic is markedly more sceptical than in the thinking-disabled tuning runs (about
     3× the critique tokens).
   - The proportionality rule (D-20) was tuned without thinking and does not hold up with it.
4. **The single agent under-claims instead.** 31 of its runs ended because it decided to finish. In sc-03, sc-04
   and sc-08 it submitted "inconclusive" with its leader at P = 0.74–0.96, so the computed gate never got a chance
   to accept a conclusive verdict.
5. **Both fall for the same traps.**
   - sc-12: both name the config change that disabled the metrics exporter instead of calling it a telemetry gap.
     That is arguably also right, but the answer sheet was fixed in advance and is not changed after the fact.
   - sc-06: the single agent always blames the feature flag that tripled writes rather than the quota that rejected them.
   - sc-13: each system once treated expected month-end load as an incident, despite the runbook.
6. **Honest "inconclusive" works.** sc-14 passed 6/6: both systems declined to name a cause and listed the missing
   load-balancer and pod evidence.
7. **Variance is real.** Only 7 of 14 scenarios gave the same score on all three repeats for either system;
   multi-agent's per-repeat accuracy ranged from 0.71 to 0.86. A single run per system would not have supported any conclusion.

### Caveats

- **Small benchmark, one model, authored scenarios.** 14 scenarios × 3 repeats is enough to see patterns, not
  enough to rank systems with confidence.
- **Tuned one way, evaluated another.** Prompts were tuned on 3 development scenarios with thinking disabled; this
  batch ran with thinking enabled, by request. Thinking changed the critic's behaviour (finding 3).
- **This batch is not exactly replayable.** It was recorded before tool calls were made sequential (D-35), so
  replaying it diverges partway through some runs. The replay mechanism itself is proven on a fresh recording
  (`docs/eval/replay-proof/`: all 18 report fields reproduced with no API key).
- **No LLM judge.** Grading is deterministic on structured reports. Free-text quality (summaries, actions) is not scored.

### What would move the numbers (acted on in round 2)

- **Tie the critic's approval to the computed checks after round 2.** If P ≥ 0.6, the margin holds and no
  contradiction is open, approve automatically unless the critic names a specific rival with direct evidence.
  That would have converted most of the multi-agent round-cap misses.
- **Specialists on a cheaper, non-thinking model; thinking only for reasoning and critique.** That would cut most of
  the 5× output-token cost.
- **A "symptom vs origin" check in the baseline's prompt** would likely close part of its gap on sc-04 and sc-06. It
  is the part of the multi-agent design that paid off.

## Round 2: tuning and a third system

**What changed (both systems unless noted; [DECISIONS.md](./DECISIONS.md) D-38 to D-49)**
- **Verifier instead of critic** (multi-agent):
  - approve by default
  - challenge only on one named failed check, with evidence
  - declare the evidence insufficient when no source can decide
  - no repeated or final-round challenges
  - a 4th round only when the last one made progress
- **Convergence** (multi-agent): a falsifier and a next test with every ranking; at most 3 active hypotheses from
  round 2.
- **New tools**: fleet-wide `scan_metrics` / `scan_errors`, fuzzy `find_services`, Kubernetes `describe_object` /
  `object_changes`.
- **Playbook prompts**: change-first triage, RED/USE, IS/IS-NOT, falsification, decision-first answers. The
  single agent got the same method plus the verifier's six checks as a self-check.
- **Fixes found on scored scenarios**, structural and disclosed:
  - explicit task budgets (D-46)
  - `no_incident` allowed over expected demand (D-47)
  - category by what changed, not how it shipped (D-45, found on development scenarios)
- **`hybrid`, a third system** (D-49; [ARCHITECTURE.md](./ARCHITECTURE.md#hybrid-one-context-scoped-workers-independent-verifier)):
  - the single agent's investigator, holding the whole investigation in one context
  - plus `delegate` (scoped deep dives by the observability or change worker over A2A)
  - plus `verify` (the independent verifier; only its approval allows a conclusive report)

**Batches** (one repeat each, thinking enabled, the same caps as round 1):
- single agent: `docs/eval/tuned/`
- multi-agent: `docs/eval/tuned-v2/`, re-run after D-46/D-47; the single agent's code did not change between the two
- hybrid: `docs/eval/hybrid/`

### Headline

| Metric | Multi-agent | Single agent | Hybrid |
|---|---|---|---|
| **Root-cause accuracy** | **0.86** | **0.89** | **0.86** |
| Outcomes | 8 MATCH, 4 PARTIAL, 2 PASS | 9 MATCH, 3 PARTIAL, 2 PASS | 9 MATCH, 2 PARTIAL, 1 MISMATCH, 2 PASS |
| Causal-chain coverage | 0.72 | 0.86 | 0.78 |
| Evidence grounding | 1.000 | 1.000 | 1.000 |
| Key-evidence recall | 0.88 | 0.79 | 0.83 |
| Tool calls per run | 26.9 | 30.8 | 36.3 |
| Model calls per run | 72.1 | 20.9 | 41.6 |
| Input tokens per run (cached) | 618k (510k) | 241k (225k) | 424k (375k) |
| Output tokens per run | 88k | 16k | 35k |
| Latency per run | 499 s | 111 s | 247 s |

### Per scenario

| Scenario | Multi-agent | Single agent | Hybrid |
|---|---|---|---|
| sc-01, 02, 03, 04, 08, 09, 11 | MATCH ×7 | MATCH ×7 | MATCH ×7 |
| sc-05 memory vs noisy neighbour | MATCH | MATCH | MISMATCH |
| sc-06 quota behind a ticket | PARTIAL | PARTIAL | PARTIAL |
| sc-07 certificate expiry | PARTIAL | PARTIAL | PARTIAL |
| sc-10 clock skew | PARTIAL | MATCH | MATCH |
| sc-12 telemetry gap | PARTIAL | PARTIAL | **MATCH** |
| sc-13 false alarm | PASS | PASS | PASS |
| sc-14 genuinely inconclusive | PASS | PASS | PASS |

### What round 2 shows

1. **Tuning fixed the stop policy.** On sc-05, sc-09 and sc-13 the multi-agent system moved from MISMATCH,
   PARTIAL and FAIL to MATCH, MATCH and PASS. Approvals now come in round 1 or 2 when the gate passes.
   Latency per run held at about 500 s.
2. **The verifier can still overreach.** On sc-07 and sc-10 the multi-agent leader was right, but the verifier
   declared the evidence insufficient. It asked for data no source holds: the certificate's x509 dates and the
   chrony journal. The hybrid's sc-05 is the same failure from the other side: one open contradiction blocked
   approval three times until the tool budget ran out.
3. **Every remaining multi-agent loss happened at a handoff, not in retrieval.** Its key-evidence recall is the
   highest of the three (0.88). It found the data and then lost the thread between agents.
4. **The hybrid keeps one context and checks once.** It matched the single agent on accuracy at 1.8× the tokens.
   It delegated sparingly (25 deep dives in 14 runs) and usually needed one verification. It was the only system
   to get sc-12: the verifier pushed it from "a config change" to "a telemetry gap caused by a config change".
5. **What collaboration is worth here.** A second look sometimes helps: sc-12 for the hybrid, sc-09 and sc-13
   for the multi-agent system. Splitting the theory across peers never helped. Specialists retrieved slightly more
   evidence but used it no better.

### Caveats

- **Noise.** These are single repeats. One PARTIAL moves the mean by 0.036. Round 1 showed per-repeat swings of
  0.15 for the same system, so the three systems are indistinguishable on accuracy, and the conclusion rests on
  cost and on the failure analysis.
- **Fixes found on scored scenarios.** D-46 and D-47 came from scored runs. Both are structural and not tied to a
  scenario's content, but they are disclosed.
- **Scale.** Every scenario fits in one context window. The argued benefit of workers at production scale is
  compression: a worker reads 10,000 log lines and returns 5. This benchmark cannot measure that.

### Real telemetry (ITBench-Lite, unscored)

Fault service named: multi-agent 2/4, **single agent 3/4**, hybrid 1/4. The single agent was also the cheapest,
at 0.28–0.45M tokens against 1.1–1.7M for the multi-agent system. Details: [ITBENCH.md](./ITBENCH.md).

