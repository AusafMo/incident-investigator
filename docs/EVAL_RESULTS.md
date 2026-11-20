# Evaluation results

**Setup**
- **Scenarios:** 14 scored scenarios (`data/scenarios/sc-*`), each run 3 times on each system, giving 84 runs and no crashes.
- **Model:** DeepSeek V4.1 Flash on BytePlus ModelArk, thinking enabled.
- **Caps per run, identical for both systems:** 3 rounds, 40 tool calls, 1.5M tokens, 1800 s.
- **Grading:** deterministic, against answer sheets fixed before the run (`data/ground_truth/`).
- **Raw data:** `docs/eval/main/` (`grades.jsonl`, `summary.json`, `results.md`); full run logs under `runs/main-*`.
- **Baseline:** one agent with the same data tools, state tools, evidence gate, confidence function, report tool,
  budgets and fault seeds, but no orchestrator, specialists, reconciler, critic or A2A
  ([ARCHITECTURE.md](./ARCHITECTURE.md#single-agent-baseline)).

## Headline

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

## Per scenario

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

## What the runs show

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

## Caveats

- **Small benchmark, one model, authored scenarios.** 14 scenarios × 3 repeats is enough to see patterns, not
  enough to rank systems with confidence.
- **Tuned one way, evaluated another.** Prompts were tuned on 3 development scenarios with thinking disabled; this
  batch ran with thinking enabled, by request. Thinking changed the critic's behaviour (finding 3).
- **This batch is not exactly replayable.** It was recorded before tool calls were made sequential (D-35), so
  replaying it diverges partway through some runs. The replay mechanism itself is proven on a fresh recording
  (`docs/eval/replay-proof/`: all 18 report fields reproduced with no API key).
- **No LLM judge.** Grading is deterministic on structured reports. Free-text quality (summaries, actions) is not scored.

## What would move the numbers

- **Tie the critic's approval to the computed checks after round 2.** If P ≥ 0.6, the margin holds and no
  contradiction is open, approve automatically unless the critic names a specific rival with direct evidence.
  That would have converted most of the multi-agent round-cap misses.
- **Specialists on a cheaper, non-thinking model; thinking only for reasoning and critique.** That would cut most of
  the 5× output-token cost.
- **A "symptom vs origin" check in the baseline's prompt** would likely close part of its gap on sc-04 and sc-06. It
  is the part of the multi-agent design that paid off.

See also: [ITBENCH.md](./ITBENCH.md) for an unscored run on real ITBench-Lite telemetry.
