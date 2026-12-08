# Evaluation results: smoke2-fork

| Metric | fork |
|---|---|
| Root-cause accuracy (mean score) | 0.33 |
| Accuracy, median of repeats per scenario | 0.33 |
| Strict accuracy (MATCH or PASS only) | 0.33 |
| Calibrated score (confident wrong = -0.5) | 0.00 |
| Confident wrong, share of runs | 0.67 |
| Crashed runs | 0 |
| Runs stopped by a budget cap | 0 |
| Causal-chain coverage | 0.67 |
| Grounding precision (cited ids that tools returned) | 1.000 |
| Key-evidence recall | 1.00 |
| Tool calls per run | 50.0 |
| Model calls per run | 39.0 |
| Input tokens per run | 614,758 |
| of which cached | 568,533 |
| Output tokens per run | 52,579 |
| Latency per run (s) | 297 |
| Failed agent tasks per run | 0.00 |
| Outcomes (pre-registered) | FAIL 1, MISMATCH 1, PASS 1 |
| Outcomes (legacy) | FAIL 1, MISMATCH 1, PASS 1 |

## Per scenario

| Scenario | Expected | fork |
|---|---|---|
| hx-02 | no_incident | PASS |
| hx-05 | noisy_neighbour on checkout-batch | MISMATCH |
| hx-20 | inconclusive | FAIL |
