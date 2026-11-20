# Evaluation results: tuned

| Metric | multi-agent | single-agent |
|---|---|---|
| Root-cause accuracy (mean score) | 0.75 | 0.89 |
| Accuracy, median of repeats per scenario | 0.75 | 0.89 |
| Causal-chain coverage | 0.83 | 0.86 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 |
| Key-evidence recall | 0.79 | 0.79 |
| Tool calls per run | 20.2 | 30.8 |
| Model calls per run | 59.1 | 20.9 |
| Input tokens per run | 326,355 | 241,006 |
| of which cached | 262,327 | 225,033 |
| Output tokens per run | 55,895 | 16,184 |
| Latency per run (s) | 305 | 111 |
| Failed agent tasks per run | 0.00 | 0.00 |
| Outcomes | FAIL 1, MATCH 8, MISMATCH 1, PARTIAL 3, PASS 1 | MATCH 9, PARTIAL 3, PASS 2 |

## Per scenario

| Scenario | Expected | multi-agent | single-agent |
|---|---|---|---|
| sc-01 | bad_deploy on orders-api | MATCH | MATCH |
| sc-02 | config_change on inventory-svc | MATCH | MATCH |
| sc-03 | feature_flag on tax-svc | MATCH | MATCH |
| sc-04 | dependency_outage on mail-relay | MATCH | MATCH |
| sc-05 | resource_exhaustion on image-resizer | MISMATCH | MATCH |
| sc-06 | quota_limit on blob-gateway | PARTIAL | PARTIAL |
| sc-07 | certificate_expiry on bank-connector | MATCH | PARTIAL |
| sc-08 | dns_failure on internal-dns | MATCH | MATCH |
| sc-09 | retry_storm on api-gateway | PARTIAL | MATCH |
| sc-10 | clock_skew on session-svc | MATCH | MATCH |
| sc-11 | data_pipeline_failure on search-indexer | MATCH | MATCH |
| sc-12 | telemetry_gap on billing-api | PARTIAL | PARTIAL |
| sc-13 | no_incident | FAIL | PASS |
| sc-14 | inconclusive | PASS | PASS |
