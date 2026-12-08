# Evaluation results: prelim-fork

| Metric | fork | single-verified |
|---|---|---|
| Root-cause accuracy (mean score) | 0.65 | 0.50 |
| Accuracy, median of repeats per scenario | 0.65 | 0.50 |
| Strict accuracy (MATCH or PASS only) | 0.50 | 0.40 |
| Calibrated score (confident wrong = -0.5) | 0.53 | 0.25 |
| Confident wrong, share of runs | 0.30 | 0.60 |
| Crashed runs | 0 | 0 |
| Runs stopped by a budget cap | 4 | 8 |
| Causal-chain coverage | 0.75 | 1.00 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 |
| Key-evidence recall | 0.97 | 0.97 |
| Tool calls per run | 56.8 | 58.9 |
| Model calls per run | 43.5 | 42.6 |
| Input tokens per run | 758,744 | 728,228 |
| of which cached | 688,243 | 658,330 |
| Output tokens per run | 66,869 | 71,643 |
| Latency per run (s) | 370 | 398 |
| Failed agent tasks per run | 0.20 | 0.00 |
| Outcomes (pre-registered) | FAIL 2, MATCH 2, PARTIAL 1, PASS 3, SERVICE_ONLY 1, UNDECIDED_RIGHT 1 | FAIL 3, MATCH 1, MISMATCH 1, PASS 3, SERVICE_ONLY 2 |
| Outcomes (legacy) | FAIL 2, MATCH 2, PARTIAL 3, PASS 3 | FAIL 3, MATCH 1, MISMATCH 1, PARTIAL 2, PASS 3 |

## Per scenario

| Scenario | Expected | fork | single-verified |
|---|---|---|---|
| hx-02 | no_incident | FAIL | FAIL |
| hx-05 | noisy_neighbour on checkout-batch | PARTIAL | MISMATCH |
| hx-06 | quota_limit on redis-shared | MATCH | MATCH |
| hx-18 | inconclusive | PASS | FAIL |
| hx-19 | inconclusive | PASS | PASS |
| hx-20 | inconclusive | FAIL | FAIL |
| hx-24 | no_incident | PASS | PASS |
| hx-25 | no_incident | PARTIAL | PASS |
| hx-26 | retry_storm on kyc-gw | PARTIAL | PARTIAL |
| hx-27 | gc_pause on usage-svc | MATCH | PARTIAL |
