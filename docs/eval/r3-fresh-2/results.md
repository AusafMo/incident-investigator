# Evaluation results: r3-fresh-2

| Metric | fork | fork-checkpoint | hybrid | multi-agent | single-agent | single-verified |
|---|---|---|---|---|---|---|
| Root-cause accuracy (mean score) | 0.83 | 0.78 | 0.78 | 0.72 | 0.76 | 0.78 |
| Accuracy, median of repeats per scenario | 0.83 | 0.78 | 0.78 | 0.72 | 0.76 | 0.78 |
| Strict accuracy (MATCH or PASS only) | 0.82 | 0.75 | 0.73 | 0.62 | 0.73 | 0.75 |
| Calibrated score (confident wrong = -0.5) | 0.75 | 0.69 | 0.66 | 0.60 | 0.64 | 0.67 |
| Confident wrong, share of runs | 0.18 | 0.20 | 0.23 | 0.23 | 0.25 | 0.23 |
| Crashed runs | 0 | 0 | 0 | 0 | 0 | 0 |
| Runs stopped by a budget cap | 1 | 2 | 0 | 2 | 6 | 0 |
| Causal-chain coverage | 0.94 | 0.93 | 0.88 | 0.77 | 0.91 | 0.94 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| Key-evidence recall | 0.96 | 0.95 | 0.97 | 0.85 | 0.97 | 0.96 |
| Tool calls per run | 47.2 | 41.1 | 47.4 | 37.8 | 48.5 | 44.5 |
| Model calls per run | 45.5 | 33.8 | 41.6 | 82.4 | 31.6 | 35.0 |
| Input tokens per run | 754,932 | 533,061 | 665,982 | 964,493 | 600,803 | 571,167 |
| of which cached | 703,648 | 495,458 | 612,358 | 800,838 | 570,251 | 532,484 |
| Output tokens per run | 44,536 | 37,665 | 49,243 | 112,442 | 35,536 | 41,087 |
| Latency per run (s) | 228 | 239 | 308 | 578 | 223 | 259 |
| Failed agent tasks per run | 0.00 | 0.02 | 0.00 | 0.03 | 0.00 | 0.00 |
| Outcomes (pre-registered) | FAIL 9, MATCH 44, PASS 5, SERVICE_ONLY 2 | FAIL 10, MATCH 42, PARTIAL 1, PASS 3, SERVICE_ONLY 2, UNDECIDED_RIGHT 1, UNDECIDED_WRONG 1 | FAIL 9, MATCH 39, MISMATCH 2, PASS 5, SERVICE_ONLY 3, UNDECIDED_RIGHT 1, UNDECIDED_WRONG 1 | FAIL 7, MATCH 33, MISMATCH 4, PARTIAL 3, PASS 4, SERVICE_ONLY 3, UNDECIDED_RIGHT 4, UNDECIDED_WRONG 2 | FAIL 13, MATCH 43, PASS 1, SERVICE_ONLY 2, UNDECIDED_RIGHT 1 | FAIL 11, MATCH 42, PASS 3, SERVICE_ONLY 3, UNDECIDED_WRONG 1 |
| Outcomes (legacy) | FAIL 9, MATCH 44, PARTIAL 2, PASS 5 | FAIL 10, MATCH 42, MISMATCH 1, PARTIAL 4, PASS 3 | FAIL 9, MATCH 39, MISMATCH 1, PARTIAL 6, PASS 5 | FAIL 7, MATCH 33, MISMATCH 3, PARTIAL 13, PASS 4 | FAIL 13, MATCH 43, PARTIAL 3, PASS 1 | FAIL 11, MATCH 42, MISMATCH 1, PARTIAL 3, PASS 3 |

## Per scenario

| Scenario | Expected | fork | fork-checkpoint | hybrid | multi-agent | single-agent | single-verified |
|---|---|---|---|---|---|---|---|
| hy-01 | no_incident | FAIL | FAIL | FAIL | FAIL | FAIL | FAIL |
| hy-02 | config_change on stock-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-03 | no_incident | FAIL | FAIL | FAIL | PARTIAL | FAIL | FAIL |
| hy-04 | dns_failure on dns-core | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-05 | bad_deploy on session-api | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hy-06 | no_incident | PASS | FAIL | FAIL | FAIL | FAIL | FAIL |
| hy-07 | inconclusive | FAIL | PASS | FAIL | FAIL | FAIL | FAIL |
| hy-08 | certificate_expiry on pricing-svc | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-09 | inconclusive | PASS | FAIL | FAIL | FAIL | FAIL | PASS |
| hy-10 | config_change on fraud-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-11 | schema_change on upload-svc | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hy-12 | schema_change on coupon-store | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hy-13 | feature_flag on geo-svc | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-14 | dependency_outage on push-store | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hy-15 | gc_pause on ranking-svc | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-16 | quota_limit on coupon-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-17 | feature_flag on usage-engine | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-18 | no_incident | FAIL | FAIL | FAIL | FAIL | FAIL | FAIL |
| hy-19 | quota_limit on inbox-worker | MATCH | MATCH | MATCH | MATCH | PARTIAL | MATCH |
| hy-20 | data_pipeline_failure on payout-etl | MATCH | PARTIAL | MATCH | MISMATCH | MATCH | PARTIAL |
| hy-21 | retry_storm on subscription-api | PARTIAL | PARTIAL | PARTIAL | PARTIAL | MATCH | PARTIAL |
| hy-22 | code_defect on ranking-engine | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hy-23 | resource_exhaustion on risk-worker | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hy-24 | inconclusive | FAIL | FAIL | FAIL | PASS | FAIL | FAIL |
| hy-25 | telemetry_gap on shipping-engine | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-26 | noisy_neighbour on rating-batch | MATCH | MISMATCH | PARTIAL | PARTIAL | MATCH | MATCH |
| hy-27 | resource_exhaustion on stock-worker | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-28 | clock_skew on ranking-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-29 | dependency_outage on pg-main | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-30 | bad_deploy on invoice-store | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-01 | no_incident | PASS | PASS | PASS | PASS | FAIL | PASS |
| hz-02 | feature_flag on review-worker | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-03 | data_pipeline_failure on loyalty-etl | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-04 | clock_skew on search-gw | MATCH | MATCH | PARTIAL | MATCH | MATCH | MATCH |
| hz-05 | resource_exhaustion on usage-gw | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hz-06 | feature_flag on catalog-api | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-07 | noisy_neighbour on warehouse-batch | MATCH | MATCH | PARTIAL | MISMATCH | MATCH | MISMATCH |
| hz-08 | code_defect on booking-store | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-09 | schema_change on returns-gw | MATCH | MATCH | MATCH | MISMATCH | MATCH | MATCH |
| hz-10 | dependency_outage on kafka-bus | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hz-11 | resource_exhaustion on fraud-api | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-12 | bad_deploy on tax-svc | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-13 | config_change on risk-worker | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-14 | config_change on email-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-15 | inconclusive | FAIL | FAIL | PASS | PASS | FAIL | FAIL |
| hz-16 | inconclusive | FAIL | FAIL | PASS | FAIL | PASS | FAIL |
| hz-17 | quota_limit on pg-main | MATCH | PARTIAL | MISMATCH | MATCH | PARTIAL | PARTIAL |
| hz-18 | dependency_outage on notify-store | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-19 | no_incident | FAIL | PASS | PASS | PASS | FAIL | PASS |
| hz-20 | no_incident | PASS | PARTIAL | PASS | PARTIAL | FAIL | FAIL |
| hz-21 | dns_failure on dns-core | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-22 | no_incident | FAIL | FAIL | FAIL | PARTIAL | FAIL | FAIL |
| hz-23 | bad_deploy on usage-engine | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-24 | retry_storm on booking-engine | PARTIAL | MATCH | PARTIAL | MATCH | PARTIAL | MATCH |
| hz-25 | inconclusive | PASS | FAIL | FAIL | FAIL | FAIL | FAIL |
| hz-26 | telemetry_gap on notify-api | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-27 | certificate_expiry on booking-api | MATCH | MATCH | PARTIAL | MATCH | MATCH | MATCH |
| hz-28 | quota_limit on dns-core | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-29 | gc_pause on fx-engine | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-30 | schema_change on billing-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
