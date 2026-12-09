# Evaluation protocol, round 3

Status: FROZEN (round-3 code; nothing has run)

Round 3 runs the full design that [EVAL_PROTOCOL.md](EVAL_PROTOCOL.md) §2.5 pre-registered and promised "whatever
the sample shows", which was never run: only the 30 × 2 sample was. Since then the shipped code changed (critic
evidence re-check D-51, budget hints actually reaching the model D-52, live connectors, two new experimental arms),
and the 30 held-out worlds were looked at while changing it. So round 3 uses fresh worlds and a fresh freeze.

This file is frozen (status line changed to FROZEN, commit tagged) before any round-3 run. After that, changes go in
an amendments section with the reason, made before the affected runs, as in round 1. §6 records the pre-freeze
fairness review and what changed because of it.

## 1. Question

Primary, unchanged from round 1: **does adding collaboration to a single investigator improve strict root-cause
accuracy, at what cost?** Arms:

| Key | Arm | Status |
| --- | --- | --- |
| A | `single-agent`: one investigator | core |
| V | `single-verified`: one investigator + critic with evidence re-check | core, the shipped default |
| H | `hybrid`: lead + two helpers + critic | experiment |
| M | `multi-agent`: orchestrator + specialist subagents (brief-based handoff) + critic | experiment |
| F | `fork`: C's investigator that, once two hypotheses are active, forks once into up to 3 whole-conversation copies (one per hypothesis, 2/3 of the remaining queries split between them), + critic | experiment |
| C | `fork-checkpoint`: V's investigator plus one checkpoint note once 20 of 60 queries are spent and fewer than two hypotheses are active ("propose your competing root-cause hypotheses now … then test them"), + critic; no forking | experiment, product candidate |

C exists because F needs the checkpoint to fork at all (without it the first proposal came at query 44–57 of 60).
F−C isolates forking; C−V isolates the checkpoint. Both were designed from preliminary runs on hx worlds only
(`docs/eval/prelim-fork/`, `docs/eval/prelim2-fork/`), never on round-3 worlds; see §6 for what that does and does
not protect against.

Secondary (exploratory, unadjusted): H−V, M−V, F−V, C−V and F−C. (Round 1's secondary M−H is replaced by M−V: the
question for every experiment is now whether it beats the shipped default.)

**Product decision (pre-registered, separate from the research family).** The shipped default changes from V to C
only if all of these hold; otherwise V stays, and no other arm is considered for the default in round 3:

1. on the fresh synthetic set, C−V strict accuracy has a point estimate ≥ +0.05 and an (unadjusted) 95% bootstrap CI
   whose lower bound is above 0;
2. on the fresh set's **conclusive** truths alone, C−V ≥ −0.05 (point estimate), so that a gain cannot come only
   from answering "inconclusive" more often (§4, floors);
3. on the 11 new ITBench scenarios, C−V ≥ −0.05 (point estimate);
4. C's tokens (input + output, crashed runs excluded) are ≤ 1.15× V's. In the preliminary runs the ratio was 0.97
   [0.79, 1.16], so this condition is not expected to decide anything; it guards against a surprise.

`analyze_final.py --default-rule` computes each condition and the decision.

## 2. Data

- **Primary set (fresh).** 60 new synthetic worlds from `scripts/scenarios/heldout.py` with its unchanged
  pre-registered fault/difficulty matrix (30 per seed): prefix `hy` with seed S1, prefix `hz` with seed S2.
  - S1 = SHA-256("<SHA of the commit tagged `eval-r3-code`>:<randomness of drand quicknet round R>"), first 40 hex;
    S2 = SHA-256(S1), first 40 hex. R is a public randomness-beacon round named in this file before it is tagged and
    published only after the tag exists, so nobody (the author included) can see or steer the worlds before the
    freeze, for example by amending commits until the SHA gives an easy set.
  - If a set fails `scripts/scenarios/validate.py` (the validator is outcome-blind: scale, realism and matrix checks),
    attempt k = 1..9 uses SHA-256("<seed>:<k>"). Every attempt is recorded in the freeze record below. A dry run with a
    stand-in beacon value needed 3 attempts for one set (a world with 492–494 metric series, under the 500 minimum).
  - The generator is not changed for round 3. Worlds are generated after the freeze and not inspected before the
    run, apart from the validator's pass/fail. The manifest hashes every answer sheet and every world directory.
- **Real telemetry.** ITBench-Lite, the same 16 scenarios as round 1, run in full. As in round 1 (A7.4): itb-001 is
  left out of every total (no application alert, no usable answer); the 4 contaminated scenarios (016, 021, 034, 080)
  are reported apart from the 11 new ones; the alert-service and flagd floors are reported. ITBench was seen in round
  1, so it is a check on real telemetry, not an unseen set.
- **Regression (contaminated, reported separately, never in the headline).** The round-1 worlds hx-01..30, 1 repeat,
  to compare with the published sample per arm.

## 3. Runs

| Set | Scenarios | Repeats | Arms | Runs |
| --- | --- | --- | --- | --- |
| Fresh synthetic (primary) | 60 | 3 | 6 | 1080 |
| ITBench | 16 (15 analysed) | 3 | 6 | 288 |
| hx regression | 30 | 1 | 6 | 180 |

**Precision.** From the round-1 sample (30 × 2) on the **strict** metric, the per-scenario paired SD projected to 3
repeats is 0.31–0.36 across contrasts, so at 60 scenarios the unadjusted 95% half-width is ≈ ±0.08–0.09
(≈ ±0.10–0.12 at the Bonferroni level for five contrasts, a conservative stand-in for Holm, which adjusts p-values,
not intervals). The 90% half-width is ≈ ±0.07, so "equivalent" (90% CI inside ±0.15) is reachable when the true
difference is near zero. "Helps" needs an estimate ≥ δ = 0.15, so a true difference of exactly 0.15 is declared
"helps" about half the time; effects of about 0.25 or more are detected reliably. (An earlier draft quoted
±0.066 / ±0.087 from the lenient-score SD that round 1 had already retracted, A7.3.)

**Identical for every arm:** model `deepseek-v4-1-flash-261017` and endpoint, `LLM_THINKING=enabled`,
`LLM_REASONING_EFFORT=high`, caps (3 rounds, 60 data queries, 4M tokens, 3000 s, and no shorter per-agent time
limit: `AGENT_MAX_SECONDS=3000`, see row 15), ephemeral read-only knowledge base,
local synthetic Slack, no web search, record mode with one cache directory per run. Every launch line passes
`--sealed`, which refuses to start if a web-search key, a Slack token or channel, or `KB_DIR` is set, or if the mode
or per-run cache is wrong. It checks the parsed settings, because empty values in the environment are ignored (round
1, A7.1), and each run's `meta.json` records web search, Slack and knowledge-base state. The run location's `.env`
holds only the endpoint and key. The critic's 3 re-check queries come out of the same 60 in every arm that has a
critic.

**Matched on data queries, not compute.** The caps bound data queries, tokens and time. Arms differ in model calls by
design: F's forks each carry the whole conversation and run in parallel (prelim: F 53.6 model calls per run, C 43.3).
So F−C measures forking together with the extra compute it brings; cost is reported next to every contrast.

**Order.** Repeats outermost: one batch per repeat (`--first-repeat r --repeats 1`), run in the order fresh-1,
ITBench-1, fresh-2, ITBench-2, fresh-3, ITBench-3, hx-1, so stopping after a complete repeat leaves a balanced design.
Within a repeat the (scenario, arm) jobs are shuffled with a seeded RNG (seed S1 and the repeat number) so no arm
systematically runs at busier moments. Concurrency 16. Latency is reported but indicative (shared load).

**Crashes** are recorded and scored 0 (strict), never dropped or re-run, and left out of cost (they record no usage).

**Outages.** After each batch, `scripts/outage.py` counts runs hit by the provider: crashed, or with an agent failure
(AGENT_FAILED event or a failure in `state.json`) that names a model-client error. Tool faults that the simulated
sources inject do not count. If more than 5% of a batch's runs were hit, the batch is void: its directory is renamed
`<batch>-void`, kept, and the same launch line is re-run in full for every arm under the name `<batch>b`. The
decision uses error logs only, never results.

## 4. Metrics and analysis

`scripts/analyze_final.py --round 3`, with round 1's statistics unchanged (its round-1 output is byte-identical):

- **Primary metric:** strict accuracy (MATCH or PASS = 1, else 0). On ITBench: the ITBench strict hit.
- **Primary contrasts:** V−A, H−A, M−A, F−A, C−A. α = 0.05 two-sided, minimum effect of interest δ = 0.15.
  Two-level bootstrap (10 000 resamples: scenarios, then repeats within scenario), percentile CIs (unadjusted), and a
  sign-flip permutation test on the per-scenario differences (Monte Carlo with 100 000 flips at 60 scenarios; exact
  only below 18). Holm adjusts the permutation p-values over the five primary contrasts.
- **Decisions** (as the code computes them): "helps" if the Holm-adjusted p < 0.05 and the estimate ≥ +δ; "hurts" if
  the adjusted p < 0.05 and the estimate ≤ −δ; "equivalent" if the 90% CI lies inside ±δ (TOST); otherwise
  "inconclusive". (Round 1 §2.3 described the first two in terms of a Holm-adjusted CI; the script has always used the
  adjusted p-value, and that is what decides.)
- **Split by expected verdict.** Every contrast is also reported on conclusive truths alone and on inconclusive or
  no-incident truths alone (exploratory, unadjusted). Reason: on an inconclusive truth, a report scores PASS when
  its missing-evidence or not-checked text names one of the sheet's keywords, which include the generic word `logs`,
  so in practice any inconclusive answer passes there. The grader and keywords are frozen with the generator and
  are not changed (round-1 comparability), but the split, the floors and default-rule condition 2 make a gain that
  comes only from abstaining visible.
- **Floors** (strict accuracy of a trivial policy): on synthetic sets, "always inconclusive, naming the missing
  source" (the share of inconclusive truths) and "always no incident"; on ITBench, "name the first alerting service"
  and "always flagd, feature_flag, conclusive" (0.73 on the 15 scenarios: a high floor, so ITBench strict accuracy
  near that value means little).
- **Secondary, exploratory:** H−V, M−V, F−V, C−V, F−C; calibrated score; confident-and-wrong rate; verdict mix; cost
  ratios to A and C/V (input + output tokens, model calls, crashes excluded) with bootstrap CIs; how often F forked,
  and F's results split by fired / not fired. That split conditions on something that happens during the run, so it
  is descriptive only.
- Sets are analysed separately. Only the fresh synthetic set drives the headline.

## 5. Freeze checklist

1. All code merged; `uv run pytest -q` passes; F and C final (d2c1137 and ae92b6b).
2. `analyze_final.py` extended and run on existing batches (prelim2-fork, sample-itb); round-1 output unchanged.
3. Job shuffle, one-repeat batches, `--sealed`, per-run cache, the outage check and `--verify` implemented and tested.
4. Independent review of this protocol for fairness, findings answered in §6, and a second pass on the answers.
5. R set to a quicknet round about 20 minutes ahead; status set to FROZEN; committed; `scripts/freeze_r3.py` tags
   `eval-r3-code`, waits for R, generates and validates the worlds, writes the manifest and fills in the record below.
6. The launch commands below are run unchanged, from a worktree at the commit that records the freeze.

## 6. Pre-freeze fairness review

An independent reviewer (a separate AI agent, given this protocol and the code but not the author's conclusions)
audited the draft at eac61ea. Its findings and what was done:

| # | Finding | Response |
| --- | --- | --- |
| 1 | On inconclusive truths any abstention passes (keyword `logs`), and C's preliminary gain over V came from those worlds, so the default rule could be met by abstaining more | Accepted. Split by expected verdict, abstention floors, and default-rule condition 2 (C−V ≥ −0.05 on conclusive truths) plus condition 3 (ITBench). Grader and keywords unchanged (frozen with the generator; round-1 comparability). |
| 2 | ITBench analysis could not run (wrong directory, different row format) and round-1 A7.4 rules were dropped | Accepted. `analyze_final.py` reads ITBench batches, leaves out itb-001, splits new and contaminated scenarios, reports both floors; run on `sample-itb`. |
| 3 | Freeze script recorded nothing (placeholders and status line missing) and was untracked | Accepted. Status line and placeholders added; the script fails if any is missing; committed before tagging; dry-run tested. |
| 4 | Empty values in the launch environment are ignored, so web search, real Slack and the knowledge base depended on `.env` | Accepted. `--sealed` preflight on parsed settings, state recorded in `meta.json`, LLM-only `.env` in the run worktree. |
| 5 | The cost condition was neither computed nor defined; crashes deflate cost | Accepted. C/V ratio computed (input + output tokens, crashes excluded, bootstrap CI); stated that it is not expected to bind. |
| 6 | Precision claims used the retracted lenient SD; "Holm half-width" and "exact" test were misnamed; the decision rule's wording differed from the code | Accepted. Strict-metric precision recomputed (§3); Bonferroni named as such; Monte Carlo test named; the code's rule is the stated rule; power at Δ = δ stated. |
| 7 | The author could steer the seed by amending commits and previewing worlds | Accepted. Seed mixes in a drand beacon round published after the tag. Residual: an author could abandon a freeze and start again with a later round; the tag can be created once, and every attempt is in git history. |
| 8 | No rule for a failed validation; world files not hashed | Accepted. Logged deterministic retries (k = 1..9); world-directory hashes in the manifest. |
| 9 | Re-running a voided repeat was undefined and would double-count; "fails" undefined; arms with more model calls are more exposed | Accepted. One batch per repeat; `scripts/outage.py` defines a hit from error logs; a void batch is kept as `-void` and re-run in full for every arm. Exposure differs by arm by design and is reported per arm. |
| 10 | The fresh worlds come from the same generator and matrix that C and F were tuned on (hx); only V, C and F got post-round-1 design attention | Accepted as a disclosure. Fresh seeds remove instance-level overfitting, not distribution-level tuning. ITBench is the only out-of-distribution check, and it was seen in round 1. |
| 11 | Arms are matched on data queries, not compute; F−C mixes forking with extra compute | Accepted as a disclosure (§3) with cost next to every contrast. |
| 12 | A's prompt asks it to be decisive ("inconclusive only when…"); V's verify prompt has no such line, which shifts verdict calibration on non-conclusive truths | Disclosed, not changed: A is round 1's baseline and changing it breaks comparability. The split by expected verdict shows the effect. |
| 13 | Fired/not-fired split is post-treatment; the "only adds F and C" claim was inaccurate (M−H → M−V); record mode overwrote cache entries across repeats, so earlier batches cannot be replayed | Accepted. Split labelled descriptive; contrast change stated (§1); one cache directory per run (`LLM_CACHE_PER_RUN`), which also explains why the earlier replay proof failed. A replay of a recorded round-3 smoke batch is checked before launch (row 14). |
| 14 | (Found by the author in that smoke test, not by the reviewer.) Even with one cache per run, a recorded run missed on replay at its fourth request: the "N data queries left" hint (D-52) was computed after each tool call finished, so parallel calls in one turn got numbers that depended on completion order | Fixed before freeze (daf6044): the count is taken when the call starts. With the number masked, every system's scripted requests are byte-identical before and after, so only the hint's count changed; it applies to every arm the same way. Forks run in parallel against one shared budget, so `fork` runs can still differ on replay; that arm's recordings are kept but not claimed to replay. A second smoke test still missed on every arm: the knowledge base stamps each service record with the time it was synced, and topology evidence hashed that stamp into its id, so every run's ids differed. Fixed (843e794): the stamp is left out of the records; a test fails on the old code. Evidence ids do not affect scoring, only replay and cross-run comparison of cited ids. |
| 15 | (Found by the author while diffing that smoke test's replay misses.) Besides the run's 3000 s wall cap, every agent invocation had its own 300 s limit (the framework's tool-loop duration and the runtime's per-task timeout). A single investigator (A, V, C) does all its work in one invocation, while H and M split work across agents that each get 300 s, so under provider load the single-investigator arms were more likely to be cut short by time. In earlier batches about half of single investigators were active for more than 280 s. | Fixed for round 3 (6a9aaef): the limit is a setting, `AGENT_MAX_SECONDS`, still 300 s by default for the product, set to 3000 s for round 3 so the run's wall cap is the only time limit for every arm; `--sealed` refuses a value below the run cap. Round 1 and the preliminary runs had the 300 s limit. |
| 16 | Remaining replay limits, stated rather than fixed | A source's circuit breaker recovers on a timer, and H, M and F run agents in parallel against one shared budget, so their transcripts depend on timing. Exact replay is claimed only where a check confirms it (§ Replay check below); every run's recordings are kept either way. |

### Second pass

The same reviewer checked the answers above against the code at 1438b13 and found no remaining blocker. What it
raised and what changed (0f6a841):

- **Outage check misread errors** (it read the wrong field, counted the nudge's quote of the model's text, counted
  bare `TimeoutError`, which is the runtime's own per-task limit, and missed status errors whose class name was
  lost). Fixed: `payload.error` only, the nudge and data-tool failures ignored, status-code messages matched, the
  runtime keeps the exception type; tests inject provider errors on both the in-process and the runtime path.
- **S1 recorded as the generation seed.** The record now lists S1 and S2 (base, beacon-derived; S1 is also the
  shuffle seed) apart from the seeds each set was actually generated with.
- **Nothing verified the worlds at launch.** `freeze_r3.py --verify` regenerates hy and hz from the recorded seeds
  and checks every world and answer sheet against the manifest; it is the first launch step.
- **Analysis lines broke after a void; no rule for a second void.** Void batches take `b`, `c`, …; every void is
  kept; the analysis uses each repeat's last non-void batch.
- **Pre-existing: parallel calls near the cap could spend the critic's reserve.** The reserve check compared against
  finished queries only, so several calls issued in one turn at query 56 could all pass. Queries in flight now count.
  A test reproduces it (fails on the old code). With the hint's count masked, every system's scripted requests are
  identical before and after. This affected round 1 and the preliminary runs of every critic arm near the cap; it is
  fixed for all arms in round 3.
- **Notes taken as such:** condition 2 is a point estimate with slack on 46 scenarios and condition 3 rests on 11
  noisy ITBench scenarios (both are guards, not tests); the beacon value is checked by two relays agreeing, not by
  BLS verification; a missing input to the default rule now keeps V; `--sealed` also refuses `SIMULATED_VIA_MCP`.
- **Seed residual (finding 7).** The tag is local, so an author could delete it and freeze again with a later round.
  Publishing the FROZEN commit and tag before round R would close this; the repository has no public remote yet, so
  instead every freeze attempt is kept in this file's git history and the tag is created once.

### Replay check

Before freezing, a sealed smoke batch of A, V and C on two hx worlds is recorded and replayed offline; the result is
written here.

Result (6a9aaef, `AGENT_MAX_SECONDS=3000`): 6 runs (A, V, C × hx-05, hx-12) recorded with `--sealed`, then replayed
with `LLM_MODE=replay`: 0 replay misses; outcome, verdict, root cause, queries, cited evidence ids and key-evidence
recall identical for all 6. H, M and F are not claimed to replay (row 16).

## Amendments (after the freeze)

- **A1. Beacon read (freeze tooling only, before any world was generated).** `freeze_r3.py` tagged
  `eval-r3-code` = 8cfb8f4, waited for round 34655776, and stopped because one of its two relays
  (drand.cloudflare.com) refused the request (HTTP 403 to Python's default user agent; curl was served) while the
  other (api.drand.sh) returned the round. The script now sends a generic user agent. The tag can be created
  only once, so a `--resume` mode was added: it uses the existing tag and requires four relays (api, api2, api3 and
  cloudflare) to return the same value; all four did. No world had been generated and the seed rule is unchanged.
  The run code is unchanged: `git diff --stat eval-r3-code HEAD` lists only this protocol, the manifest and
  `scripts/freeze_r3.py`.

- **A2. Fork fired / not fired (analysis tooling, added while the first batch ran).** §4 promises how often F
  forked and F's results split by fired / not fired, but no script computed it. `scripts/fork_fired.py` does,
  descriptively, with C's result on the same scenario and repeat beside each group. It reads events only and changes
  no run or score; on the preliminary batch it reproduces the recorded 18/20.

- **A3. Stopped by the user during ITBench repeat 3 (written before the pooled ITBench results were computed).**
  The run was stopped by the user at 77 of 96 runs of `r3-itb-3`, after `r3-fresh-1..3` (complete, 1080 runs, 0
  provider hits), `r3-itb-1` and `r3-itb-2` (complete, 0 provider hits). `r3-hx-1` was not run. Following §3 ("stopping
  after a complete repeat leaves a balanced design"), ITBench is analysed on repeats 1 and 2 only; the 77 runs of
  repeat 3 are kept in the run directory but used nowhere. The fresh-set analysis and every fresh-set decision are
  unaffected. Default-rule condition 3 is computed on the two ITBench repeats. The hx regression comparison is not
  available for round 3. Analysis lines as run:
  `analyze_final.py docs/itbench/r3-itb-1 docs/itbench/r3-itb-2 --round 3 --out docs/itbench/r3-itb-analysis.md`;
  the fresh and default-rule lines unchanged.

## Freeze record

Beacon: drand quicknet round `34655776` (about 20 minutes after this commit).

- Beacon: drand quicknet round `34655776`, randomness `daf2f8459f858b050064f99f5d5fd9e5c50d6df3d36824a99250e2147c842a4a`
- `eval-r3-code` = `8cfb8f4f77fa5fc0ea1dccdb62022d107779cba5`
- S1 = `a3f87b1253201a5d874ceed97383a217fef6bc0b` (also the shuffle seed)
- S2 = `bc9840d24c4b19bef8442dd60173fc2b23bb628e`
- hy generated with seed `a3f87b1253201a5d874ceed97383a217fef6bc0b`
- hz generated with seed `bc9840d24c4b19bef8442dd60173fc2b23bb628e`
- Answer-sheet and world manifest: `3b965083c9bb09fd190277ef452a0939abebbfe68ac73a7091840cf2bdfb2c66` (212 entries)
- Generation attempts:
  - hy attempt 0: seed a3f87b1253201a5d874ceed97383a217fef6bc0b: VALID
  - hz attempt 0: seed bc9840d24c4b19bef8442dd60173fc2b23bb628e: VALID


## Launch commands

Run at the commit that records this freeze (`git diff --stat eval-r3-code HEAD` lists only this protocol, the
manifest and scripts/freeze_r3.py, amendment A1), from a worktree whose `.env` holds only `LLM_BASE_URL` and `LLM_API_KEY`, after
`uv run python scripts/freeze_r3.py --verify` passes there. After each batch,
`uv run python scripts/outage.py <batch dir>`. A void batch is renamed `<batch>-void` and re-run with the same
line under the batch name `<batch>b` (a second void: `<batch>c`, and so on; every void is kept and reported).
The analysis takes, for each repeat, the last non-void batch of that repeat.

```bash
LLM_MODEL=deepseek-v4-1-flash-261017 LLM_MODE=record LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 AGENT_MAX_SECONDS=3000 LLM_CACHE_PER_RUN=true LLM_CACHE_DIR=runs/llm-cache-r3 RUNS_DIR=runs/r3 uv run investigator eval --batch r3-fresh-1 --scenarios hy-01,hy-02,hy-03,hy-04,hy-05,hy-06,hy-07,hy-08,hy-09,hy-10,hy-11,hy-12,hy-13,hy-14,hy-15,hy-16,hy-17,hy-18,hy-19,hy-20,hy-21,hy-22,hy-23,hy-24,hy-25,hy-26,hy-27,hy-28,hy-29,hy-30,hz-01,hz-02,hz-03,hz-04,hz-05,hz-06,hz-07,hz-08,hz-09,hz-10,hz-11,hz-12,hz-13,hz-14,hz-15,hz-16,hz-17,hz-18,hz-19,hz-20,hz-21,hz-22,hz-23,hz-24,hz-25,hz-26,hz-27,hz-28,hz-29,hz-30 --systems single-agent,single-verified,hybrid,multi-agent,fork,fork-checkpoint --repeats 1 --first-repeat 1 --concurrency 16 --shuffle-seed a3f87b1253201a5d874ceed97383a217fef6bc0b --sealed --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_MODEL=deepseek-v4-1-flash-261017 LLM_MODE=record LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 AGENT_MAX_SECONDS=3000 LLM_CACHE_PER_RUN=true LLM_CACHE_DIR=runs/llm-cache-r3 RUNS_DIR=runs/r3 uv run investigator itbench run 1 2 4 5 6 7 8 9 12 13 14 15 16 21 34 80 --batch r3-itb-1 --systems single-agent,single-verified,hybrid,multi-agent,fork,fork-checkpoint --repeats 1 --first-repeat 1 --concurrency 16 --shuffle-seed a3f87b1253201a5d874ceed97383a217fef6bc0b --sealed --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_MODEL=deepseek-v4-1-flash-261017 LLM_MODE=record LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 AGENT_MAX_SECONDS=3000 LLM_CACHE_PER_RUN=true LLM_CACHE_DIR=runs/llm-cache-r3 RUNS_DIR=runs/r3 uv run investigator eval --batch r3-fresh-2 --scenarios hy-01,hy-02,hy-03,hy-04,hy-05,hy-06,hy-07,hy-08,hy-09,hy-10,hy-11,hy-12,hy-13,hy-14,hy-15,hy-16,hy-17,hy-18,hy-19,hy-20,hy-21,hy-22,hy-23,hy-24,hy-25,hy-26,hy-27,hy-28,hy-29,hy-30,hz-01,hz-02,hz-03,hz-04,hz-05,hz-06,hz-07,hz-08,hz-09,hz-10,hz-11,hz-12,hz-13,hz-14,hz-15,hz-16,hz-17,hz-18,hz-19,hz-20,hz-21,hz-22,hz-23,hz-24,hz-25,hz-26,hz-27,hz-28,hz-29,hz-30 --systems single-agent,single-verified,hybrid,multi-agent,fork,fork-checkpoint --repeats 1 --first-repeat 2 --concurrency 16 --shuffle-seed a3f87b1253201a5d874ceed97383a217fef6bc0b --sealed --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_MODEL=deepseek-v4-1-flash-261017 LLM_MODE=record LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 AGENT_MAX_SECONDS=3000 LLM_CACHE_PER_RUN=true LLM_CACHE_DIR=runs/llm-cache-r3 RUNS_DIR=runs/r3 uv run investigator itbench run 1 2 4 5 6 7 8 9 12 13 14 15 16 21 34 80 --batch r3-itb-2 --systems single-agent,single-verified,hybrid,multi-agent,fork,fork-checkpoint --repeats 1 --first-repeat 2 --concurrency 16 --shuffle-seed a3f87b1253201a5d874ceed97383a217fef6bc0b --sealed --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_MODEL=deepseek-v4-1-flash-261017 LLM_MODE=record LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 AGENT_MAX_SECONDS=3000 LLM_CACHE_PER_RUN=true LLM_CACHE_DIR=runs/llm-cache-r3 RUNS_DIR=runs/r3 uv run investigator eval --batch r3-fresh-3 --scenarios hy-01,hy-02,hy-03,hy-04,hy-05,hy-06,hy-07,hy-08,hy-09,hy-10,hy-11,hy-12,hy-13,hy-14,hy-15,hy-16,hy-17,hy-18,hy-19,hy-20,hy-21,hy-22,hy-23,hy-24,hy-25,hy-26,hy-27,hy-28,hy-29,hy-30,hz-01,hz-02,hz-03,hz-04,hz-05,hz-06,hz-07,hz-08,hz-09,hz-10,hz-11,hz-12,hz-13,hz-14,hz-15,hz-16,hz-17,hz-18,hz-19,hz-20,hz-21,hz-22,hz-23,hz-24,hz-25,hz-26,hz-27,hz-28,hz-29,hz-30 --systems single-agent,single-verified,hybrid,multi-agent,fork,fork-checkpoint --repeats 1 --first-repeat 3 --concurrency 16 --shuffle-seed a3f87b1253201a5d874ceed97383a217fef6bc0b --sealed --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_MODEL=deepseek-v4-1-flash-261017 LLM_MODE=record LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 AGENT_MAX_SECONDS=3000 LLM_CACHE_PER_RUN=true LLM_CACHE_DIR=runs/llm-cache-r3 RUNS_DIR=runs/r3 uv run investigator itbench run 1 2 4 5 6 7 8 9 12 13 14 15 16 21 34 80 --batch r3-itb-3 --systems single-agent,single-verified,hybrid,multi-agent,fork,fork-checkpoint --repeats 1 --first-repeat 3 --concurrency 16 --shuffle-seed a3f87b1253201a5d874ceed97383a217fef6bc0b --sealed --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
LLM_MODEL=deepseek-v4-1-flash-261017 LLM_MODE=record LLM_THINKING=enabled LLM_REASONING_EFFORT=high WEB_SEARCHES_PER_RUN=0 AGENT_MAX_SECONDS=3000 LLM_CACHE_PER_RUN=true LLM_CACHE_DIR=runs/llm-cache-r3 RUNS_DIR=runs/r3 uv run investigator eval --batch r3-hx-1 --scenarios hx-01,hx-02,hx-03,hx-04,hx-05,hx-06,hx-07,hx-08,hx-09,hx-10,hx-11,hx-12,hx-13,hx-14,hx-15,hx-16,hx-17,hx-18,hx-19,hx-20,hx-21,hx-22,hx-23,hx-24,hx-25,hx-26,hx-27,hx-28,hx-29,hx-30 --systems single-agent,single-verified,hybrid,multi-agent,fork,fork-checkpoint --repeats 1 --first-repeat 1 --concurrency 16 --shuffle-seed a3f87b1253201a5d874ceed97383a217fef6bc0b --sealed --rounds 3 --tool-calls 60 --tokens 4000000 --wall-seconds 3000 --web-searches 0
```

Analysis (with `b`/`c` names substituted for any void batch):

```bash
uv run python scripts/analyze_final.py docs/eval/r3-fresh-{1,2,3} --round 3 --out docs/eval/r3-fresh-analysis.md
uv run python scripts/analyze_final.py docs/itbench/r3-itb-{1,2,3} --round 3 --out docs/itbench/r3-itb-analysis.md
uv run python scripts/analyze_final.py docs/eval/r3-hx-1 --round 3 --out docs/eval/r3-hx-analysis.md
uv run python scripts/analyze_final.py --default-rule docs/eval/r3-fresh-analysis.json docs/itbench/r3-itb-analysis.json
```

