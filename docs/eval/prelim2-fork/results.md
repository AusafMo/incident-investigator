# Evaluation results: prelim2-fork

| Metric | fork | fork-checkpoint | single-verified |
|---|---|---|---|
| Root-cause accuracy (mean score) | 0.57 | 0.78 | 0.57 |
| Accuracy, median of repeats per scenario | 0.57 | 0.78 | 0.57 |
| Strict accuracy (MATCH or PASS only) | 0.55 | 0.70 | 0.50 |
| Calibrated score (confident wrong = -0.5) | 0.39 | 0.62 | 0.33 |
| Confident wrong, share of runs | 0.40 | 0.30 | 0.50 |
| Crashed runs | 0 | 0 | 0 |
| Runs stopped by a budget cap | 1 | 2 | 1 |
| Causal-chain coverage | 0.88 | 0.96 | 1.00 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 | 1.000 |
| Key-evidence recall | 0.97 | 0.97 | 0.97 |
| Tool calls per run | 50.2 | 50.8 | 53.1 |
| Model calls per run | 53.6 | 43.3 | 43.6 |
| Input tokens per run | 908,047 | 696,379 | 726,215 |
| of which cached | 830,598 | 632,550 | 666,765 |
| Output tokens per run | 63,928 | 61,384 | 57,846 |
| Latency per run (s) | 306 | 350 | 331 |
| Failed agent tasks per run | 0.10 | 0.00 | 0.00 |
| Outcomes (pre-registered) | FAIL 7, MATCH 6, PASS 5, SERVICE_ONLY 1, UNDECIDED_WRONG 1 | FAIL 3, MATCH 5, MISMATCH 1, PASS 9, SERVICE_ONLY 2 | FAIL 7, MATCH 5, MISMATCH 1, PASS 5, SERVICE_ONLY 2 |
| Outcomes (legacy) | FAIL 7, MATCH 6, MISMATCH 1, PARTIAL 1, PASS 5 | FAIL 3, MATCH 5, PARTIAL 3, PASS 9 | FAIL 7, MATCH 5, PARTIAL 3, PASS 5 |

## Per scenario

| Scenario | Expected | fork | fork-checkpoint | single-verified |
|---|---|---|---|---|
| hx-02 | no_incident | PASS PASS | PASS PASS | PASS FAIL |
| hx-05 | noisy_neighbour on checkout-batch | MATCH MATCH | PARTIAL MATCH | MATCH PARTIAL |
| hx-06 | quota_limit on redis-shared | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-18 | inconclusive | FAIL FAIL | PASS PASS | FAIL FAIL |
| hx-19 | inconclusive | FAIL PASS | FAIL FAIL | PASS FAIL |
| hx-20 | inconclusive | FAIL FAIL | PASS PASS | FAIL FAIL |
| hx-24 | no_incident | PASS PASS | PASS FAIL | PASS PASS |
| hx-25 | no_incident | FAIL FAIL | PASS PASS | PASS FAIL |
| hx-26 | retry_storm on kyc-gw | PARTIAL MATCH | MATCH PARTIAL | PARTIAL PARTIAL |
| hx-27 | gc_pause on usage-svc | MATCH MISMATCH | MATCH PARTIAL | MATCH MATCH |
