# Evaluation results: r3-fresh-3

| Metric | fork | fork-checkpoint | hybrid | multi-agent | single-agent | single-verified |
|---|---|---|---|---|---|---|
| Root-cause accuracy (mean score) | 0.78 | 0.82 | 0.76 | 0.76 | 0.82 | 0.80 |
| Accuracy, median of repeats per scenario | 0.78 | 0.82 | 0.76 | 0.76 | 0.82 | 0.80 |
| Strict accuracy (MATCH or PASS only) | 0.75 | 0.82 | 0.73 | 0.68 | 0.78 | 0.77 |
| Calibrated score (confident wrong = -0.5) | 0.65 | 0.73 | 0.65 | 0.68 | 0.74 | 0.71 |
| Confident wrong, share of runs | 0.23 | 0.17 | 0.25 | 0.13 | 0.17 | 0.20 |
| Crashed runs | 0 | 0 | 0 | 0 | 0 | 0 |
| Runs stopped by a budget cap | 0 | 0 | 2 | 3 | 8 | 1 |
| Causal-chain coverage | 0.90 | 0.94 | 0.94 | 0.80 | 0.94 | 0.91 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| Key-evidence recall | 0.97 | 0.96 | 0.97 | 0.91 | 0.96 | 0.96 |
| Tool calls per run | 46.6 | 39.9 | 48.4 | 39.8 | 47.0 | 45.0 |
| Model calls per run | 45.9 | 33.0 | 43.0 | 85.1 | 30.5 | 36.4 |
| Input tokens per run | 754,677 | 516,440 | 678,158 | 1,031,192 | 569,915 | 599,597 |
| of which cached | 704,435 | 481,067 | 625,184 | 851,345 | 539,341 | 559,674 |
| Output tokens per run | 43,914 | 36,059 | 46,810 | 120,130 | 34,472 | 41,502 |
| Latency per run (s) | 246 | 240 | 311 | 631 | 237 | 263 |
| Failed agent tasks per run | 0.00 | 0.00 | 0.00 | 0.05 | 0.00 | 0.02 |
| Outcomes (pre-registered) | FAIL 11, MATCH 42, MISMATCH 2, PASS 3, SERVICE_ONLY 1, UNDECIDED_RIGHT 1 | FAIL 9, MATCH 44, MISMATCH 1, PASS 5, UNDECIDED_WRONG 1 | FAIL 11, MATCH 41, MISMATCH 1, PASS 3, SERVICE_ONLY 3, UNDECIDED_WRONG 1 | FAIL 5, MATCH 36, MISMATCH 3, PARTIAL 4, PASS 5, UNDECIDED_RIGHT 3, UNDECIDED_WRONG 4 | FAIL 8, MATCH 43, PARTIAL 2, PASS 4, SERVICE_ONLY 2, UNDECIDED_WRONG 1 | FAIL 9, MATCH 41, PASS 5, SERVICE_ONLY 3, UNDECIDED_RIGHT 1, UNDECIDED_WRONG 1 |
| Outcomes (legacy) | FAIL 11, MATCH 42, MISMATCH 1, PARTIAL 3, PASS 3 | FAIL 9, MATCH 44, MISMATCH 1, PARTIAL 1, PASS 5 | FAIL 11, MATCH 41, MISMATCH 2, PARTIAL 3, PASS 3 | FAIL 5, MATCH 36, MISMATCH 5, PARTIAL 9, PASS 5 | FAIL 8, MATCH 43, MISMATCH 1, PARTIAL 4, PASS 4 | FAIL 9, MATCH 41, MISMATCH 1, PARTIAL 4, PASS 5 |

## Per scenario

| Scenario | Expected | fork | fork-checkpoint | hybrid | multi-agent | single-agent | single-verified |
|---|---|---|---|---|---|---|---|
| hy-01 | no_incident | FAIL | FAIL | FAIL | PARTIAL | PARTIAL | FAIL |
| hy-02 | config_change on stock-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-03 | no_incident | FAIL | FAIL | FAIL | PARTIAL | FAIL | FAIL |
| hy-04 | dns_failure on dns-core | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-05 | bad_deploy on session-api | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-06 | no_incident | FAIL | FAIL | FAIL | FAIL | PARTIAL | FAIL |
| hy-07 | inconclusive | FAIL | PASS | PASS | PASS | PASS | FAIL |
| hy-08 | certificate_expiry on pricing-svc | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-09 | inconclusive | FAIL | FAIL | PASS | FAIL | PASS | FAIL |
| hy-10 | config_change on fraud-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-11 | schema_change on upload-svc | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-12 | schema_change on coupon-store | PARTIAL | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hy-13 | feature_flag on geo-svc | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-14 | dependency_outage on push-store | MATCH | MATCH | MATCH | MATCH | MISMATCH | PARTIAL |
| hy-15 | gc_pause on ranking-svc | PARTIAL | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-16 | quota_limit on coupon-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-17 | feature_flag on usage-engine | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-18 | no_incident | FAIL | FAIL | FAIL | PARTIAL | FAIL | FAIL |
| hy-19 | quota_limit on inbox-worker | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-20 | data_pipeline_failure on payout-etl | MISMATCH | MATCH | MATCH | MISMATCH | MATCH | MATCH |
| hy-21 | retry_storm on subscription-api | MATCH | MATCH | PARTIAL | MATCH | PARTIAL | PARTIAL |
| hy-22 | code_defect on ranking-engine | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-23 | resource_exhaustion on risk-worker | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-24 | inconclusive | FAIL | PASS | FAIL | FAIL | PASS | FAIL |
| hy-25 | telemetry_gap on shipping-engine | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-26 | noisy_neighbour on rating-batch | MATCH | MATCH | MATCH | MISMATCH | MATCH | MATCH |
| hy-27 | resource_exhaustion on stock-worker | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-28 | clock_skew on ranking-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hy-29 | dependency_outage on pg-main | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hy-30 | bad_deploy on invoice-store | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-01 | no_incident | PASS | PASS | FAIL | PARTIAL | FAIL | PASS |
| hz-02 | feature_flag on review-worker | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-03 | data_pipeline_failure on loyalty-etl | MATCH | MATCH | MISMATCH | MATCH | MATCH | MATCH |
| hz-04 | clock_skew on search-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-05 | resource_exhaustion on usage-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-06 | feature_flag on catalog-api | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-07 | noisy_neighbour on warehouse-batch | MATCH | MISMATCH | MISMATCH | MISMATCH | MATCH | MISMATCH |
| hz-08 | code_defect on booking-store | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-09 | schema_change on returns-gw | MATCH | MATCH | MATCH | MISMATCH | MATCH | MATCH |
| hz-10 | dependency_outage on kafka-bus | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-11 | resource_exhaustion on fraud-api | MATCH | MATCH | MATCH | MATCH | MATCH | PARTIAL |
| hz-12 | bad_deploy on tax-svc | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-13 | config_change on risk-worker | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-14 | config_change on email-gw | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hz-15 | inconclusive | PASS | FAIL | FAIL | PASS | FAIL | FAIL |
| hz-16 | inconclusive | PASS | FAIL | FAIL | FAIL | PASS | PASS |
| hz-17 | quota_limit on pg-main | MATCH | MATCH | MATCH | MATCH | PARTIAL | MATCH |
| hz-18 | dependency_outage on notify-store | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hz-19 | no_incident | FAIL | PASS | FAIL | PASS | FAIL | PASS |
| hz-20 | no_incident | FAIL | PASS | FAIL | PASS | FAIL | PASS |
| hz-21 | dns_failure on dns-core | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-22 | no_incident | FAIL | FAIL | FAIL | FAIL | FAIL | FAIL |
| hz-23 | bad_deploy on usage-engine | MATCH | MATCH | MATCH | PARTIAL | MATCH | MATCH |
| hz-24 | retry_storm on booking-engine | PARTIAL | MATCH | PARTIAL | MATCH | MATCH | PARTIAL |
| hz-25 | inconclusive | FAIL | FAIL | PASS | PASS | FAIL | PASS |
| hz-26 | telemetry_gap on notify-api | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
| hz-27 | certificate_expiry on booking-api | MATCH | PARTIAL | MATCH | MATCH | MATCH | MATCH |
| hz-28 | quota_limit on dns-core | MATCH | MATCH | PARTIAL | MATCH | MATCH | MATCH |
| hz-29 | gc_pause on fx-engine | MATCH | MATCH | MATCH | MISMATCH | MATCH | MATCH |
| hz-30 | schema_change on billing-gw | MATCH | MATCH | MATCH | MATCH | MATCH | MATCH |
