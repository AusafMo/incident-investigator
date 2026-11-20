# Evaluation results: sample-hx

| Metric | hybrid | multi-agent | single-agent | single-verified |
|---|---|---|---|---|
| Root-cause accuracy (mean score) | 0.86 | 0.80 | 0.82 | 0.88 |
| Accuracy, median of repeats per scenario | 0.86 | 0.80 | 0.82 | 0.88 |
| Strict accuracy (MATCH or PASS only) | 0.80 | 0.75 | 0.80 | 0.85 |
| Calibrated score (confident wrong = -0.5) | 0.82 | 0.71 | 0.75 | 0.82 |
| Confident wrong, share of runs | 0.10 | 0.15 | 0.18 | 0.15 |
| Crashed runs | 0 | 0 | 0 | 0 |
| Runs stopped by a budget cap | 19 | 0 | 26 | 26 |
| Causal-chain coverage | 0.84 | 0.81 | 0.94 | 0.95 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 | 1.000 | 1.000 |
| Key-evidence recall | 0.96 | 0.91 | 0.97 | 0.96 |
| Tool calls per run | 48.4 | 35.0 | 50.3 | 47.7 |
| Model calls per run | 43.3 | 80.5 | 30.2 | 36.4 |
| Input tokens per run | 628,387 | 923,757 | 558,637 | 578,174 |
| of which cached | 555,838 | 761,376 | 527,667 | 526,967 |
| Output tokens per run | 50,732 | 112,165 | 32,661 | 41,892 |
| Latency per run (s) | 343 | 628 | 222 | 286 |
| Failed agent tasks per run | 0.07 | 0.00 | 0.00 | 0.00 |
| Outcomes (pre-registered) | FAIL 2, MATCH 37, PARTIAL 1, PASS 11, SERVICE_ONLY 4, UNDECIDED_RIGHT 2, UNDECIDED_WRONG 3 | FAIL 6, MATCH 38, MISMATCH 2, PARTIAL 1, PASS 7, SERVICE_ONLY 1, UNDECIDED_RIGHT 2, UNDECIDED_WRONG 3 | FAIL 8, MATCH 42, PASS 6, SERVICE_ONLY 3, UNDECIDED_WRONG 1 | FAIL 5, MATCH 42, PASS 9, SERVICE_ONLY 4 |
| Outcomes (legacy) | FAIL 2, MATCH 37, MISMATCH 3, PARTIAL 7, PASS 11 | FAIL 6, MATCH 38, MISMATCH 3, PARTIAL 6, PASS 7 | FAIL 8, MATCH 42, MISMATCH 1, PARTIAL 3, PASS 6 | FAIL 5, MATCH 42, PARTIAL 4, PASS 9 |

## Per scenario

| Scenario | Expected | hybrid | multi-agent | single-agent | single-verified |
|---|---|---|---|---|---|
| hx-01 | config_change on metering-api | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-02 | no_incident | PASS PASS | PARTIAL PASS | FAIL FAIL | PASS FAIL |
| hx-03 | feature_flag on refund-svc | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-04 | bad_deploy on thumb-engine | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-05 | noisy_neighbour on checkout-batch | MISMATCH MISMATCH | PARTIAL PARTIAL | MATCH MATCH | MATCH MATCH |
| hx-06 | quota_limit on redis-shared | PARTIAL PARTIAL | PARTIAL MATCH | MATCH MISMATCH | MATCH MATCH |
| hx-07 | dns_failure on dns-core | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-08 | quota_limit on kafka-bus | MATCH MATCH | MISMATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-09 | bad_deploy on geo-engine | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-10 | code_defect on kyc-engine | PARTIAL MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-11 | schema_change on metering-engine | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-12 | clock_skew on notify-worker | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-13 | telemetry_gap on billing-engine | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-14 | config_change on warehouse-store | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-15 | dependency_outage on pg-main | MATCH MATCH | MATCH MISMATCH | MATCH MATCH | MATCH MATCH |
| hx-16 | feature_flag on push-gw | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-17 | resource_exhaustion on payout-svc | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-18 | inconclusive | PASS PASS | FAIL FAIL | PASS FAIL | PASS FAIL |
| hx-19 | inconclusive | PASS PASS | FAIL FAIL | FAIL FAIL | PASS PASS |
| hx-20 | inconclusive | PASS FAIL | PASS FAIL | FAIL PASS | PASS FAIL |
| hx-21 | data_pipeline_failure on email-etl | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-22 | no_incident | PASS PASS | PASS PASS | PASS PASS | PASS PASS |
| hx-23 | dependency_outage on ledger-engine | MISMATCH MATCH | MATCH PARTIAL | MATCH MATCH | MATCH MATCH |
| hx-24 | no_incident | PASS PARTIAL | PASS PASS | FAIL FAIL | PASS PASS |
| hx-25 | no_incident | PASS FAIL | PASS FAIL | PASS PASS | FAIL FAIL |
| hx-26 | retry_storm on kyc-gw | PARTIAL MATCH | MATCH MISMATCH | PARTIAL PARTIAL | PARTIAL PARTIAL |
| hx-27 | gc_pause on usage-svc | PARTIAL MATCH | MATCH MATCH | MATCH PARTIAL | PARTIAL PARTIAL |
| hx-28 | certificate_expiry on media-store | MATCH MATCH | MATCH MATCH | MATCH MATCH | MATCH MATCH |
| hx-29 | schema_change on tax-worker | MATCH MATCH | PARTIAL MATCH | MATCH MATCH | MATCH MATCH |
| hx-30 | resource_exhaustion on chat-gw | MATCH PARTIAL | MATCH MATCH | MATCH MATCH | MATCH MATCH |
