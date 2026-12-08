# Evaluation results: smoke3-fork

| Metric | fork |
|---|---|
| Root-cause accuracy (mean score) | 0.50 |
| Accuracy, median of repeats per scenario | 0.50 |
| Strict accuracy (MATCH or PASS only) | 0.33 |
| Calibrated score (confident wrong = -0.5) | 0.33 |
| Confident wrong, share of runs | 0.33 |
| Crashed runs | 0 |
| Runs stopped by a budget cap | 0 |
| Causal-chain coverage | 0.00 |
| Grounding precision (cited ids that tools returned) | 1.000 |
| Key-evidence recall | 1.00 |
| Tool calls per run | 51.0 |
| Model calls per run | 58.7 |
| Input tokens per run | 1,032,505 |
| of which cached | 952,747 |
| Output tokens per run | 64,033 |
| Latency per run (s) | 295 |
| Failed agent tasks per run | 0.00 |
| Outcomes (pre-registered) | FAIL 1, PASS 1, UNDECIDED_RIGHT 1 |
| Outcomes (legacy) | FAIL 1, PARTIAL 1, PASS 1 |

## Per scenario

| Scenario | Expected | fork |
|---|---|---|
| hx-02 | no_incident | PASS |
| hx-05 | noisy_neighbour on checkout-batch | PARTIAL |
| hx-20 | inconclusive | FAIL |
