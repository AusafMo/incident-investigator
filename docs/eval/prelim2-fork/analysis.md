# prelim2-fork: analysis

There are 10 hard incidents, held out from tuning (hx-02, 05, 06, 18, 19, 20, 24, 25, 26, 27). Each system ran each incident twice. All runs used the published settings: thinking on, reasoning effort high, web search 0, 60 data queries, 3 rounds. All systems include D-52 (the budget hints reach the model).

## Systems
- **single-verified**: the reference system.
- **fork-checkpoint**: the control. It is single-verified plus one checkpoint. Once a third of the data queries are spent (20 of 60) and fewer than two hypotheses are active, one data-tool result gets a note: "propose your competing root-cause hypotheses now, at least two". It never forks.
- **fork**: the control plus forking. As soon as a proposal leaves two or more hypotheses active, the investigator forks once, before its next model call. It makes up to 3 copies of the whole conversation, one per hypothesis. They get 2/3 of the remaining queries after the critic's reserve, split evenly. Their conclusions are appended to that turn's last tool result.

The only difference between fork and fork-checkpoint is the forking. The difference between fork-checkpoint and single-verified is the checkpoint.

## Method
- **CIs:** Wilson 95% intervals for proportions (n = 20 per system).
- **Mean differences:** paired by incident, with a cluster bootstrap over the 10 incidents (4000 resamples).

## Results

| | fork | fork-checkpoint | single-verified |
|---|---|---|---|
| Fork fired | 18/20 | n/a | n/a |
| Strict accuracy | 0.55 [0.34, 0.74] | 0.70 [0.48, 0.86] | 0.50 [0.30, 0.70] |
| Calibrated score (bootstrap CI) | 0.39 [-0.01, 0.76] | 0.63 [0.29, 0.89] | 0.33 [0.03, 0.63] |
| Confident wrong | 0.40 [0.22, 0.61] | 0.30 [0.15, 0.52] | 0.50 [0.30, 0.70] |
| Verdicts (conclusive / inconclusive / no incident) | 14 / 2 / 4 | 11 / 4 / 5 | 15 / 1 / 4 |
| Data queries per run | 50.2 | 50.8 | 53.1 |
| Model calls per run | 53.6 | 43.3 | 43.6 |
| Input tokens per run | 908k | 696k | 726k |
| of which cached | 831k | 633k | 667k |
| Output tokens per run | 63.9k | 61.4k | 57.8k |
| Latency per run (s) | 306 | 350 | 331 |
| First proposal, at data query | 20–22 in 16 of 20 runs; 30 and 42; 54 and 55 in the 2 runs without a fork | 20–25 in 14 of 20 runs; 37–55 in the rest | 36–56 |

### Paired differences (bootstrap 95% CI)

| Comparison | Strict | Calibrated | Confident wrong |
|---|---|---|---|
| fork − fork-checkpoint (forking) | −0.15 [−0.50, +0.20] | −0.24 [−0.78, +0.29] | +0.10 [−0.25, +0.50] |
| fork-checkpoint − single-verified (checkpoint) | +0.20 [−0.15, +0.55] | +0.30 [−0.19, +0.79] | −0.20 [−0.55, +0.15] |
| fork − single-verified | +0.05 [−0.15, +0.25] | +0.06 [−0.23, +0.34] | −0.10 [−0.30, +0.10] |

## Where the arms differ, by incident

| Incident | Expected | fork | fork-checkpoint | single-verified |
|---|---|---|---|---|
| hx-18 | inconclusive | FAIL FAIL (r1 did not fork) | PASS PASS | FAIL FAIL |
| hx-20 | inconclusive | FAIL FAIL | PASS PASS | FAIL FAIL |
| hx-25 | no incident | FAIL FAIL | PASS PASS | PASS FAIL |

- **On hx-18 and hx-20, fork and single-verified both failed every run.** The arm that stands out is the control, fork-checkpoint, which got all four right. On hx-25, fork is one run worse than single-verified.
- **fork beat the control by one run on hx-05, hx-19 and hx-24.** On hx-26 both arms had one strict success.
- **The forks mostly refute.** Their final answers were 36 REFUTED, 13 SUPPORTED and 3 UNCLEAR. Read this as context, not as an established cause.
- **So the data does not show that forking makes the investigator overconfident.** Two other arms failed the same way. The data does show that on these incidents, the checkpoint without forking reached the "inconclusive" and "no incident" verdicts that both other arms missed.

## Caveat on the test set
- Six of the 10 incidents expect "inconclusive" or "no incident": hx-02, 18, 19, 20, 24 and 25.
- The set was picked partly because single-verified had failed on it.
- fork-checkpoint gave 4 inconclusive verdicts against 1 for single-verified, and its +0.20 gain comes almost entirely from hx-18, 20 and 25.

So the checkpoint's gain is a post-hoc hypothesis. It may not hold on the full benchmark, where most incidents are conclusive.

## D-52 (single-verified, prelim1 vs prelim2, same 10 incidents)
Between the two batches, main changed in several ways. On the simulated path, though, the only change the model can see is D-52. The prompts render byte-identical to prelim1's (checked for _common, single_agent and verify). The other changes are connectors, the webhook and the console. prelim1 also had one repeat per incident, against two here.

- **Accuracy:** strict 0.40 (n=10) vs 0.50 (n=20), a difference of +0.10 [−0.15, +0.35]. Calibrated: +0.075 [−0.30, +0.38]. Confident wrong: −0.10 [−0.35, +0.15].
- **Behaviour:**
  - Runs stopped by the budget cap: 8 of 10 vs 1 of 20.
  - Data queries per run: 58.9 vs 53.1.
  - Latency: 398 s vs 331 s.
  - First proposal: at query 57 in 9 of 10 runs, vs a spread of 36–56.

The hints change how the budget is spent, with no measurable accuracy effect at this n. The evidence that they reach the model is this change in behaviour; the LLM cache stores only responses, so the requests can't be inspected.

## Prelim1 as an A/A check
In prelim1 the fork never fired, so fork and single-verified were the same system. They still differed by +0.10 strict and +0.275 calibrated. Gaps of that size are within run-to-run noise at this n.
