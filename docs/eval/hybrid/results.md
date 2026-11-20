# Evaluation results: hybrid

| Metric | hybrid |
|---|---|
| Root-cause accuracy (mean score) | 0.86 |
| Accuracy, median of repeats per scenario | 0.86 |
| Causal-chain coverage | 0.78 |
| Grounding precision (cited ids that tools returned) | 1.000 |
| Key-evidence recall | 0.83 |
| Tool calls per run | 36.3 |
| Model calls per run | 41.6 |
| Input tokens per run | 424,076 |
| of which cached | 375,378 |
| Output tokens per run | 35,439 |
| Latency per run (s) | 247 |
| Failed agent tasks per run | 0.00 |
| Outcomes | MATCH 9, MISMATCH 1, PARTIAL 2, PASS 2 |

## Per scenario

| Scenario | Expected | hybrid |
|---|---|---|
| sc-01 | bad_deploy on orders-api | MATCH |
| sc-02 | config_change on inventory-svc | MATCH |
| sc-03 | feature_flag on tax-svc | MATCH |
| sc-04 | dependency_outage on mail-relay | MATCH |
| sc-05 | resource_exhaustion on image-resizer | MISMATCH |
| sc-06 | quota_limit on blob-gateway | PARTIAL |
| sc-07 | certificate_expiry on bank-connector | PARTIAL |
| sc-08 | dns_failure on internal-dns | MATCH |
| sc-09 | retry_storm on api-gateway | MATCH |
| sc-10 | clock_skew on session-svc | MATCH |
| sc-11 | data_pipeline_failure on search-indexer | MATCH |
| sc-12 | telemetry_gap on billing-api | MATCH |
| sc-13 | no_incident | PASS |
| sc-14 | inconclusive | PASS |
