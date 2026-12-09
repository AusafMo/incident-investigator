# Evaluation results: prelim-teamfork

| Metric | multi-agent | team-fork |
|---|---|---|
| Root-cause accuracy (mean score) | 0.80 | 0.83 |
| Accuracy, median of repeats per scenario | 0.80 | 0.83 |
| Strict accuracy (MATCH or PASS only) | 0.73 | 0.80 |
| Calibrated score (confident wrong = -0.5) | 0.77 | 0.80 |
| Confident wrong, share of runs | 0.07 | 0.07 |
| Crashed runs | 0 | 0 |
| Runs stopped by a budget cap | 1 | 0 |
| Causal-chain coverage | 0.67 | 0.77 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 |
| Key-evidence recall | 0.90 | 0.97 |
| Tool calls per run | 38.6 | 32.5 |
| Model calls per run | 84.7 | 63.6 |
| Input tokens per run | 988,302 | 3,073,169 |
| of which cached | 818,389 | 2,968,747 |
| Output tokens per run | 113,390 | 74,443 |
| Latency per run (s) | 540 | 336 |
| Failed agent tasks per run | 0.07 | 0.00 |
| Outcomes (pre-registered) | MATCH 9, MISMATCH 1, PASS 2, UNDECIDED_RIGHT 2, UNDECIDED_WRONG 1 | FAIL 1, MATCH 11, PASS 1, UNDECIDED_RIGHT 1, UNDECIDED_WRONG 1 |
| Outcomes (legacy) | MATCH 9, MISMATCH 2, PARTIAL 2, PASS 2 | FAIL 1, MATCH 11, MISMATCH 1, PARTIAL 1, PASS 1 |

## Per scenario

| Scenario | Expected | multi-agent | team-fork |
|---|---|---|---|
| hx-01 | config_change on metering-api | MATCH | MATCH |
| hx-03 | feature_flag on refund-svc | MATCH | MATCH |
| hx-05 | noisy_neighbour on checkout-batch | PARTIAL | MATCH |
| hx-07 | dns_failure on dns-core | MATCH | MATCH |
| hx-09 | bad_deploy on geo-engine | MATCH | MATCH |
| hx-11 | schema_change on metering-engine | MISMATCH | MATCH |
| hx-13 | telemetry_gap on billing-engine | MATCH | MATCH |
| hx-15 | dependency_outage on pg-main | PARTIAL | MATCH |
| hx-17 | resource_exhaustion on payout-svc | MATCH | MATCH |
| hx-19 | inconclusive | PASS | PASS |
| hx-21 | data_pipeline_failure on email-etl | MATCH | MATCH |
| hx-23 | dependency_outage on ledger-engine | MATCH | MISMATCH |
| hx-25 | no_incident | PASS | FAIL |
| hx-27 | gc_pause on usage-svc | MATCH | PARTIAL |
| hx-29 | schema_change on tax-worker | MISMATCH | MATCH |
