# Evaluation protocol, round 3 (DRAFT: not frozen, nothing has run)

Round 3 runs the full design that [EVAL_PROTOCOL.md](EVAL_PROTOCOL.md) §2.5 pre-registered and promised "whatever
the sample shows", which was never run: only the 30 × 2 sample was. Since then the shipped code changed (critic
evidence re-check D-51, budget hints actually reaching the model D-52, live connectors, a fifth experimental arm),
and the 30 held-out worlds were looked at while changing it. So round 3 uses fresh worlds and a fresh freeze.

This file is frozen (status line changed to FROZEN, commit tagged) before any round-3 run. After that, changes go in
an amendments section with the reason, made before the affected runs, as in round 1.

## 1. Question

Primary, unchanged from round 1: **does adding collaboration to a single investigator improve strict root-cause
accuracy, at what cost?** Arms:

| Key | Arm | Status |
| --- | --- | --- |
| A | `single-agent`: one investigator | core |
| V | `single-verified`: one investigator + critic with evidence re-check | core, the shipped default |
| H | `hybrid`: lead + two helpers + critic | experiment |
| M | `multi-agent`: orchestrator + specialist subagents (brief-based handoff) + critic | experiment |
| F | `fork`: one investigator that forks into whole-conversation copies, one per open hypothesis, + critic | experiment |

Secondary (exploratory, unadjusted): each experimental arm against V, the shipped default. This answers the product
question "should anything replace the default?".

## 2. Data

- **Primary set (fresh).** 60 new synthetic worlds from `scripts/scenarios/heldout.py` with its unchanged
  pre-registered fault/difficulty matrix, generated twice: prefix `hy` with seed S1 and prefix `hz` with seed S2.
  S1 is the frozen code tag's commit SHA; S2 is SHA-256(S1) (first 40 hex). Nobody picks instances; the generator
  is not changed for round 3. Worlds are generated after the freeze and not inspected before the run, apart from the
  validator's pass/fail.
- **Real telemetry.** ITBench-Lite, the same 16 scenarios as round 1 (selection rule unchanged).
- **Regression (contaminated, reported separately, never in the headline).** The round-1 worlds hx-01..30, 1 repeat,
  to compare with the published sample per arm.

## 3. Runs

| Set | Scenarios | Repeats | Arms | Runs |
| --- | --- | --- | --- | --- |
| Fresh synthetic (primary) | 60 | 3 | 5 | 900 |
| ITBench | 16 | 3 | 5 | 240 |
| hx regression | 30 | 1 | 5 | 150 |

60 × 3 instead of round 1's planned 30 × 5: the same unit of analysis (scenario), more scenarios. With the round-1
per-scenario paired SD (≈ 0.26 at 3 repeats), the unadjusted 95% half-width is ≈ 0.066 and ≈ 0.084 Holm-adjusted
over four contrasts (round 1's plan: 0.072 / 0.087).

**Identical for every arm:** model and endpoint, `LLM_THINKING=enabled`, `LLM_REASONING_EFFORT=high`, no web search,
caps (3 rounds, 60 data queries, 4M tokens, 3000 s), local synthetic Slack, ephemeral knowledge base, record mode
with a fresh cache directory. The critic's 3 re-check queries come out of the same 60 in every arm that has a critic.

**Order.** Repeats outermost (so stopping after a complete repeat leaves a balanced design); within a repeat, the
(scenario, arm) jobs are shuffled with a seeded RNG (seed S1) so no arm systematically runs at busier moments.
Concurrency 16. Latency is reported but indicative (shared load).

**Crashes** are recorded and scored 0 (strict), never dropped or re-run. A provider outage that fails more than 5%
of a repeat's runs voids that whole repeat, which is then re-run in full for every arm (decided by the error log, not
by results).

## 4. Metrics and analysis

Unchanged from round 1 (`scripts/analyze_final.py`, extended only to add arm F to the primary contrasts):

- **Primary metric:** strict accuracy (MATCH or PASS = 1, else 0).
- **Primary contrasts:** V−A, H−A, M−A, F−A. Holm-corrected, α = 0.05 two-sided, minimum effect of interest
  δ = 0.15. Two-level bootstrap (10 000 resamples: scenarios, then repeats within scenario), percentile CIs, with an
  exact sign-flip permutation test as confirmation.
- **Decisions** per round 1 §2.3: "helps", "hurts", "equivalent" (TOST within ±δ) or "inconclusive".
- **Secondary, exploratory:** H−V, M−V, F−V; calibrated score; confident-and-wrong rate; verdict mix; cost ratios
  (tokens: input, cached, output; model calls) with bootstrap CIs; how often F actually forked, and F's results
  split by fired / not fired.
- Sets are analysed separately. Only the fresh synthetic set drives the headline.

## 5. Freeze checklist

1. All code merged; `uv run pytest -q` passes; fork trigger final (from its second preliminary run, on hx worlds only).
2. `analyze_final.py` extended for F and run on an existing batch; output committed.
3. Job shuffle implemented and tested.
4. Independent review of this protocol for fairness, findings answered in an amendments section.
5. Status set to FROZEN; commit tagged `eval-r3-code`; S1 = that SHA; worlds generated and validated.
6. Launch commands written below, then run unchanged.

## Launch commands

To be written at freeze.
