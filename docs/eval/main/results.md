# Evaluation results: main

| Metric | multi-agent | single-agent |
|---|---|---|
| Root-cause accuracy (mean score) | 0.80 | 0.82 |
| Accuracy, median of repeats per scenario | 0.89 | 0.89 |
| Causal-chain coverage | 0.75 | 0.80 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 |
| Key-evidence recall | 0.79 | 0.81 |
| Tool calls per run | 29.6 | 32.5 |
| Model calls per run | 83.6 | 24.0 |
| Input tokens per run | 575,460 | 259,230 |
| of which cached | 457,478 | 243,566 |
| Output tokens per run | 88,481 | 16,384 |
| Latency per run (s) | 490 | 114 |
| Failed agent tasks per run | 0.02 | 0.00 |
| Outcomes | FAIL 1, MATCH 23, MISMATCH 2, PARTIAL 11, PASS 5 | FAIL 1, MATCH 23, PARTIAL 13, PASS 5 |

## Per scenario

| Scenario | Expected | multi-agent | single-agent |
|---|---|---|---|
| sc-01 | bad_deploy on orders-api | MATCH MATCH MATCH | MATCH MATCH MATCH |
| sc-02 | config_change on inventory-svc | MATCH MATCH MATCH | MATCH MATCH MATCH |
| sc-03 | feature_flag on tax-svc | PARTIAL MATCH MATCH | MATCH PARTIAL MATCH |
| sc-04 | dependency_outage on mail-relay | MATCH MATCH MATCH | PARTIAL PARTIAL MATCH |
| sc-05 | resource_exhaustion on image-resizer | PARTIAL MATCH MATCH | MATCH MATCH MATCH |
| sc-06 | quota_limit on blob-gateway | MATCH PARTIAL MATCH | PARTIAL PARTIAL PARTIAL |
| sc-07 | certificate_expiry on bank-connector | PARTIAL PARTIAL MISMATCH | MATCH PARTIAL MATCH |
| sc-08 | dns_failure on internal-dns | MATCH MATCH MATCH | PARTIAL MATCH MATCH |
| sc-09 | retry_storm on api-gateway | PARTIAL MATCH MATCH | PARTIAL MATCH MATCH |
| sc-10 | clock_skew on session-svc | MATCH MATCH MATCH | MATCH MATCH MATCH |
| sc-11 | data_pipeline_failure on search-indexer | PARTIAL PARTIAL MISMATCH | PARTIAL MATCH MATCH |
| sc-12 | telemetry_gap on billing-api | PARTIAL PARTIAL PARTIAL | PARTIAL PARTIAL PARTIAL |
| sc-13 | no_incident | FAIL PASS PASS | PASS PASS FAIL |
| sc-14 | inconclusive | PASS PASS PASS | PASS PASS PASS |
