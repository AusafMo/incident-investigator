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
| First proposal, at data query | about 20 (two runs at 54 and 55) | 20–25 in 13 of 20 runs; 37–55 in the rest | 36–56 |

### Paired differences (bootstrap 95% CI)

| Comparison | Strict | Calibrated | Confident wrong |
|---|---|---|---|
| fork − fork-checkpoint (forking) | −0.15 [−0.50, +0.20] | −0.24 [−0.78, +0.29] | +0.10 [−0.25, +0.50] |
| fork-checkpoint − single-verified (checkpoint) | +0.20 [−0.15, +0.55] | +0.30 [−0.19, +0.79] | −0.20 [−0.55, +0.15] |
| fork − single-verified | +0.05 [−0.15, +0.25] | +0.06 [−0.23, +0.34] | −0.10 [−0.30, +0.10] |

## Where fork and its control differ
- **The control did better on three incidents.** On hx-18 and hx-20 the expected verdict is inconclusive; on hx-25 it is no incident. fork got all six runs wrong (FAIL), each with a conclusive wrong answer. fork-checkpoint got all six right.
- **fork did better on four incidents, by one run each:** hx-05, hx-19, hx-24 and hx-26.
- **The forks mostly refute.** Their final answers were 36 REFUTED, 13 SUPPORTED and 3 UNCLEAR.

A possible mechanism, not established: refuting the alternatives makes the surviving hypothesis look confirmed. So the investigator concludes even when nothing positively proves it, which is wrong on incidents whose right answer is "inconclusive" or "no incident". This was found after looking at the results, from 3 incidents; treat it as a hypothesis to test.

## D-52 alone (single-verified, prelim1 vs prelim2, same 10 incidents)
- **Accuracy:** strict 0.40 (n=10) vs 0.50 (n=20), a difference of +0.10 [−0.15, +0.35]. Calibrated: +0.075 [−0.30, +0.38]. Confident wrong: −0.10 [−0.35, +0.15].
- **Behaviour:**
  - Runs stopped by the budget cap: 8 of 10 vs 1 of 20.
  - Data queries per run: 58.9 vs 53.1.
  - Latency: 398 s vs 331 s.
  - First proposal: at query 57 in 9 of 10 runs, vs a spread of 36–56.

The hints change how the budget is spent, with no measurable accuracy effect at this n.

## Prelim1 as an A/A check
In prelim1 the fork never fired, so fork and single-verified were the same system. They still differed by +0.10 strict and +0.275 calibrated. Gaps of that size are within run-to-run noise at this n.
