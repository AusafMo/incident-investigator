# Evaluation protocol, round 4

Status: NOT RUN (draft, never frozen). A preliminary on 15 already-seen worlds (`docs/eval/prelim-teamfork/`, D-55)
showed no sign of team-fork beating the default (strict 0.80 vs single-verified 0.87 on the same worlds, older runs) at
5× the tokens, with 4 of 15 runs past the token cap, so the full round was not run. The protocol, the fixes from the
second AI model's review and the tooling are kept for a later attempt with a bounded shared history.

Round 4 tests one new experimental system, the **forked team** (`team-fork`): the multi-agent team with every role
started as a fork of one shared history instead of a fresh agent given a brief. Round 3's `fork` arm was a different
design (the single investigator split into one copy per hypothesis, with no team and no roles), so round 3 says
nothing about this one.

This file is frozen (status line changed to FROZEN, commit tagged by `scripts/freeze_r4.py`) before any round-4 run.
After that, changes go in an amendments section with the reason, made before the affected runs. §6 records the
pre-freeze fairness review.

## 1. Question

Primary: **does starting each role of the multi-agent team as a fork of the team's shared history, rather than from
a brief, improve strict root-cause accuracy, and does the result beat the shipped default?**

| Key | Arm | Status |
| --- | --- | --- |
| A | `single-agent`: one investigator | core |
| V | `single-verified`: one investigator + critic with evidence re-check | core, the shipped default |
| M | `multi-agent`: orchestrator + specialist roles, each a fresh agent given a brief (the request and a view of the shared state) + critic | experiment |
| T | `team-fork`: M's orchestrator code, rounds, roles, dispatch, caps and stop rules unchanged; each role call copies one shared conversation (every earlier role's request, tool calls with full results, and answer) and the copy assumes the role (its instructions and request in one message); its work is appended to the shared conversation. The critic is a fork too. | experiment, product candidate |

T−M isolates the handoff: the same team and control loop, with and without the shared history. T differs from M in
three further ways, all consequences of forking, disclosed rather than separated: every role has the same system
prompt (the team's common method, with the role's own instructions moved into its fork message), every role is
offered every role's tools with its own enforced by middleware (so all forks share one cached prompt prefix), and T
runs in process while M's roles are A2A servers (the transport does not change what the model receives:
`tests/fixtures/parity.json`). M's critic is independent of the team's reasoning; T's critic reads it.

Primary contrasts (Holm over the two): **T−M** and **T−V**.

Secondary (exploratory, unadjusted): M−V, T−A, V−A, M−A. The last three repeat round-3 contrasts on new worlds.

**Product decision (pre-registered).** The shipped default changes from V to T only if all of these hold:

1. on the fresh set, T−V strict accuracy has a point estimate ≥ +0.05 and an (unadjusted) 95% bootstrap CI whose
   lower bound is above 0;
2. on the fresh set's conclusive truths alone, T−V ≥ −0.05 (point estimate), so a gain cannot come only from
   answering "inconclusive" more often;
3. on the 11 new ITBench scenarios, T−V ≥ −0.05 (point estimate);
4. T's tokens (input + output, crashed runs excluded) are ≤ 1.15× V's.

If 1–3 hold and 4 fails, V stays the default and T is documented as an opt-in for accuracy at its measured cost.
Otherwise T stays an experiment. A missing input keeps V. `analyze_final.py --round 4 --default-rule` computes each
condition and the decision. Condition 4 is expected to fail (round 3: M used 1.75× A's tokens, and T resends the
shared history on every model call, mostly from the prompt cache); it is kept so that "better" and "better and as
cheap" stay distinct.

## 2. Data

- **Primary set (fresh).** 60 new synthetic worlds from `scripts/scenarios/heldout.py` with its unchanged
  pre-registered fault/difficulty matrix: prefix `hv` with seed S1, prefix `hw` with seed S2, derived exactly as in
  round 3 (§2 there): S1 = SHA-256("<SHA of the commit tagged `eval-r4-code`>:<randomness of drand quicknet round
  R>"), first 40 hex; S2 = SHA-256(S1), first 40 hex; R is named in this file before the tag and published after it;
  four relays must agree. Logged deterministic retries if a set fails the outcome-blind validator. The worlds are
  generated after the freeze and not inspected before the run. The manifest (`MANIFEST-R4.sha256`) hashes every
  answer sheet and world directory; `freeze_r4.py --verify` checks them at the run location.
- **Real telemetry.** ITBench-Lite, the same 16 scenarios and round-1 A7.4 rules as round 3: itb-001 left out, the 4
  contaminated scenarios reported apart from the 11 new ones, both floors reported. ITBench has been seen in rounds
  1 and 3, so it is a check on real telemetry, not an unseen set.
- No regression set: round 3 already compared the arms with the published round-1 sample.

## 3. Runs

| Set | Scenarios | Repeats | Arms | Runs |
| --- | --- | --- | --- | --- |
| Fresh synthetic (primary) | 60 | 3 | 4 | 720 |
| ITBench | 16 (15 analysed) | 3 | 4 | 192 |

**Precision.** From round 3's fresh set (60 scenarios × 3 repeats, strict metric), the per-scenario paired SD was
0.30–0.43 (M−V 0.32, M−A 0.43, V−A 0.30). With a similar SD, T−M and T−V have a 95% half-width of about ±0.08–0.11
(about ±0.09–0.13 at the Bonferroni level for two contrasts). "Helps" needs an estimate ≥ δ = 0.15 with a
Holm-adjusted p < 0.05, so a true gain of about 0.15 is declared "helps" about half the time and gains of about 0.25
or more reliably; smaller real gains will show as "inconclusive". In round 3, M−V was −0.117 [−0.217, −0.022]: if T
recovers what M loses to V, T−M would be of that size, near the edge of what this design detects.

**Identical for every arm:** as round 3 §3: model `deepseek-v4-1-flash-261017` and endpoint,
`LLM_THINKING=enabled`, `LLM_REASONING_EFFORT=high`, caps (3 rounds, 60 data queries, 4M tokens, 3000 s, and
`AGENT_MAX_SECONDS=3000`), ephemeral read-only knowledge base, local synthetic Slack, no web search, record mode with
one cache directory per run, `--sealed` on every launch line, an LLM-only `.env` at the run location. The critic's 3
re-check queries come out of the same 60 in every arm with a critic.

**Matched on data queries, not compute.** T resends the whole shared history on every model call of every role, so
it uses more tokens than M. The 4M-token cap applies to T as to every arm; a run that reaches it ends with a report
from what is known and is scored like any other. The pre-freeze smoke test (§6) reports T's token use against the
cap so that this is known before the freeze.

**Order.** Repeats outermost, one batch per repeat: fresh-1, ITBench-1, fresh-2, ITBench-2, fresh-3, ITBench-3. Within
a repeat the (scenario, arm) jobs are shuffled with seed S1 and the repeat number. Concurrency 16.

**Crashes** are scored 0 (strict), never dropped or re-run, and left out of cost. **Outages:** `scripts/outage.py`
after each batch, the 5% void rule and `b`/`c` re-runs of round 3 §3, unchanged.

## 4. Metrics and analysis

`scripts/analyze_final.py --round 4`, with the statistics of rounds 1 and 3 unchanged (their outputs are
byte-identical):

- **Primary metric:** strict accuracy. On ITBench: the ITBench strict hit.
- **Primary contrasts:** T−M, T−V. α = 0.05 two-sided, δ = 0.15. Two-level bootstrap (10 000 resamples), sign-flip
  permutation test (Monte Carlo, 100 000 flips), Holm over the two primary contrasts. Decisions as in round 3 §4:
  "helps" (adjusted p < 0.05 and estimate ≥ +δ), "hurts" (adjusted p < 0.05 and ≤ −δ), "equivalent" (90% CI inside
  ±δ), otherwise "inconclusive".
- **Split by expected verdict** (conclusive truths; inconclusive or no-incident truths), exploratory, unadjusted;
  on ITBench, new and contaminated scenarios. Floors as round 3.
- **Secondary, exploratory:** M−V, T−A, V−A, M−A; calibrated score; cost ratios to A and T/V (input + output tokens,
  model calls, crashes excluded) with bootstrap CIs; per arm, the share of runs that end on a budget cap (the token
  cap in particular), the prompt-cache share of input tokens, and the critic's decisions (approve, challenge,
  insufficient, no incident) with the confident-and-wrong rate, to show whether T's critic, which reads the team's
  reasoning, approves more and is wrong more often than M's.
- Sets are analysed separately; the fresh set drives the headline.

## 5. Freeze checklist

1. All code merged; `uv run pytest -q` passes; T final.
2. `analyze_final.py` extended for round 4; round-3 output on the round-3 batches unchanged.
3. Pre-freeze smoke test of T recorded in §6 (completion, failures, tokens against the cap, cache share).
4. Independent review of this protocol for fairness, answered in §6.
5. R set to a quicknet round about 20 minutes ahead; status set to FROZEN; committed; `scripts/freeze_r4.py` tags
   `eval-r4-code`, waits for R, generates and validates the worlds, writes the manifest and fills in the record below.
6. The launch commands below are run unchanged, from a worktree at the commit that records the freeze.

## 6. Pre-freeze review and smoke test

To be filled before the freeze.

## Amendments (after the freeze)

None.

## Freeze record

<!-- freeze record -->

## Launch commands

To be written at freeze.
