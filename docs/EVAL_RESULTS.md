# Evaluation results

> **About the review.** The protocol and the final review were written by an AI model (Claude Fable), run as a
> sub-agent of the coding assistant, not by a person. It is a second model, not an independent party: it had the
> project's context, designed the protocol, and later reviewed the run it designed. Its numbers can be checked
> against the committed grade files with `scripts/analyze_final.py`.

**The result to quote is the pre-registered sample run below.** It was designed by that AI model, frozen
before running, and run on 30 held-out worlds that no system had seen. Rounds 1 and 2 further down are the
development history that led to it.

The published numbers describe the code at the `eval-final` tag; the shipped critic now also re-runs the queries
behind its key evidence before it may approve ([D-51](./DECISIONS.md)), which was not evaluated.

## Pre-registered sample run (held-out)

**Protocol:** [EVAL_PROTOCOL.md](./EVAL_PROTOCOL.md).
- **Arms:** single agent (A), single agent with an independent verifier (V), hybrid (H: one investigator with
  delegated workers and the verifier), and the multi-agent system (M). Tools, evidence gate, confidence function
  and caps are identical.
- **Worlds:** 30 held-out, generated at the freeze from the release tag's SHA. Each has 40-60 services, 20k+ log
  lines, symptom propagation, unrelated movers, near-miss decoys and flaky tools. There are 23 conclusive,
  4 no-incident and 3 inconclusive truths, at easy, medium and hard difficulty.
- **Run:** 2 repeats × 4 arms = 240 runs. One model with thinking on and effort high, caps of 60 tool calls and
  3 rounds or verifications, no web search, recorded.
- **Clean run:** 0 crashes and 0.74 agent failures per 1,000 model calls (abort line: 20). Grounding precision is
  1.000 in every run but one. The single agent's hx-03 r1 scores 0.985, because its free text cites one evidence id
  no tool returned; it is filed as a bug (§2.6). The arm mean is 0.9997.
- **Data:** `docs/eval/sample-hx/` (`grades.jsonl`, `analysis.md`).

### Pre-registered decisions (strict accuracy, primary; paired by scenario, Holm-corrected, δ = 0.15)

| Contrast | Estimate | 95% CI | 90% CI | Decision by rule |
|---|---|---|---|---|
| Single + verifier − single | +0.050 | [−0.08, +0.18] | [−0.07, +0.17] | inconclusive |
| Hybrid − single | +0.000 | [−0.17, +0.17] | [−0.13, +0.15] | equivalent, but fragile: the upper bound sits exactly on the 0.15 margin, and the hx-26 sensitivity row makes it inconclusive |
| Multi-agent − single | −0.050 | [−0.22, +0.10] | [−0.18, +0.08] | inconclusive |

No architecture is shown to help or to hurt, and none of the secondary contrasts is significant. The one
"equivalent" is not robust, since the hx-26 sensitivity row makes it inconclusive. As A7
anticipated, the sample is powered only for effects of about 0.25 or more, and the full run (5 repeats) is
committed to as the next step.

### Per arm

| | Single | Single + verifier | Hybrid | Multi-agent |
|---|---|---|---|---|
| Strict accuracy | 0.80 | **0.85** | 0.80 | 0.75 |
| Calibrated score (confident wrong = −0.5) | 0.75 | **0.83** | **0.83** | 0.71 |
| Confident wrong, share of runs | 0.18 | 0.15 | **0.10** | 0.15 |
| Strict, conclusive truths | **0.91** | **0.91** | 0.80 | 0.83 |
| Strict, no-incident truths | 0.50 | 0.62 | **0.75** | **0.75** |
| Strict, inconclusive truths | 0.33 | 0.67 | **0.83** | 0.17 |
| **Tokens per run vs single** [95% CI] | 1.00 | 1.05 [0.95, 1.16] | 1.15 [1.04, 1.25] | **1.75 [1.55, 1.97]** |
| **Model calls per run vs single** | 1.00 | 1.21 [1.12, 1.30] | 1.44 [1.33, 1.55] | **2.67 [2.42, 2.92]** |
| Uncached input tokens vs single | 1.00 | 1.65 | 2.3 | **5.2** |
| Output tokens vs single | 1.00 | 1.3 | 1.6 | **3.4** |
| Data tool calls per run | 50.3 | 47.7 | 48.4 | 35.0 |
| Latency per run (s; measured under extra load, A8) | 222 | 286 | 343 | 628 |
| Key-evidence recall (grounding) | 0.97 | 0.96 | 0.96 | 0.91 |
| Grounding precision (cited ids a tool returned) | 0.9997 | 1.000 | 1.000 | 1.000 |
| Runs stopped by the 60-call cap | 26 / 60 | 26 / 60 | 19 / 60 | 0 / 60 |

### What it shows

The wording below follows the AI final review ([FINAL_REVIEW.md](./FINAL_REVIEW.md)), which tightened
several of the first draft's claims.

1. **Splitting the investigation produced no detectable gain.** At 95%, strict-accuracy gains above +0.10
   (multi-agent) and +0.17 (hybrid) are excluded, while model calls rose 2.7× and 1.4×, and output tokens 3.4× and
   1.6×. This run does not test *why* (for example, information lost at handoffs).
2. **A verifier on a single-context investigator abstained correctly more often; the same verifier inside the
   multi-agent arm did not.** On the 7 worlds whose right answer is "nothing is broken" or "cannot tell", correct
   abstentions were 6/14 (single), 9/14 (single + verifier), 11/14 (hybrid) and 7/14 (multi-agent). This is not
   significant, and it is confounded: every inconclusive-truth run in the single-context arms hit the tool cap.
3. **The verifier alone costs no root-cause accuracy; the hybrid and multi-agent arms trade some.** On conclusive
   truths single + verifier equals the single agent (0.91, paired +0.00 [−0.07, +0.07]). The hybrid is −0.11
   [−0.24, 0.00] and multi-agent −0.09 [−0.22, +0.04].
4. **The tool cap.** It stopped 32-43% of the single-context arms' runs and never a multi-agent run, whose round
   structure binds it first (35 data calls per run against 50 for the single agent). Capped single-context runs
   scored 0.62 strict against 0.94 for uncapped ones, partly because the cap hits hard worlds more. Any handicap
   falls on the single-context arms, so multi-agent not winning is robust to it.

**Final assertion (AI review).** On 30 pre-registered, held-out synthetic incident worlds (one model,
two repeats), neither adding peers that split the investigation nor adding workers that dig for a single
investigator detectably improved root-cause accuracy, while cost rose 1.4-2.7× in model calls. Adding only an
independent verifier cost about 21% more model calls, cost no root-cause accuracy, and had the best point estimates
for knowing when not to answer, though that is not significant and is confounded with the tool cap. This
**qualifies** the hypothesis that one context beats a team: it fits the literature, where decomposition pays for
parallel breadth or context overflow, and these worlds needed neither. The full run, and worlds that exceed one
context, are needed to settle it.

### Caveats

- 2 repeats, 30 worlds, one model. The CIs are ±0.13-0.22, and the decision rules give one fragile "equivalent";
  the rest are inconclusive.
- The worlds are synthetic, though generated by rule from a seed nobody chose, with realistic scale and noise.
- Latency is reported, but it was measured while the ITBench batch also ran (A8), so treat it as indicative. Tokens
  and model calls are unaffected.
- The hx-26 sensitivity row (also accepting `config_change`) adds 0.03 to the single and single + verifier arms.
  It turns hybrid − single from "equivalent" into "inconclusive" (90% CI [−0.17, +0.10]) and moves multi-agent −
  single to −0.08 (still inconclusive).

## ITBench-Lite sample (real telemetry, secondary)

The 11 new scenarios, chosen by rule (itb-001 excluded, A7), with 1 repeat: strict 5/11 for the single agent,
3/11 for single + verifier, 5/11 for the hybrid and 5/11 for the multi-agent system. The trivial "always flagd"
floor would match all 11, so a stricter count is the service the flag acts on. Named in any verdict, that is 2, 3,
3 and 3 of 11; strictly (a conclusive verdict with a matching category), it is 2, 0, 2 and 2. The impact time precedes the injected change in about half of these worlds (A6), which hurts every
arm. On real telemetry no arm is reliable, and none is better than the others. Details are in
[ITBENCH.md](./ITBENCH.md).

## History: round 1, multi-agent vs single agent (3 repeats)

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
  replaying it diverges partway through some runs. The replay mechanism was proven on a fresh recording when it
  was made (`docs/eval/replay-proof/`: all 18 report fields reproduced with no API key). That recording no longer
  replays: in December 2026 the first model request misses the cache even when run at the commit that recorded it,
  so something outside the repo (an environment or dependency difference) changed the request key. Not yet fixed.
- **No LLM judge.** Grading is deterministic on structured reports. Free-text quality (summaries, actions) is not scored.

### What would move the numbers (acted on in round 2)

- **Tie the critic's approval to the computed checks after round 2.** If P ≥ 0.6, the margin holds and no
  contradiction is open, approve automatically unless the critic names a specific rival with direct evidence.
  That would have converted most of the multi-agent round-cap misses.
- **Specialists on a cheaper, non-thinking model; thinking only for reasoning and critique.** That would cut most of
  the 5× output-token cost.
- **A "symptom vs origin" check in the baseline's prompt** would likely close part of its gap on sc-04 and sc-06. It
  is the part of the multi-agent design that paid off.

## History: round 2, tuning and a third system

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

