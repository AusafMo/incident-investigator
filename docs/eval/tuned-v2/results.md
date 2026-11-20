# Evaluation results: tuned-v2

| Metric | multi-agent |
|---|---|
| Root-cause accuracy (mean score) | 0.86 |
| Accuracy, median of repeats per scenario | 0.86 |
| Causal-chain coverage | 0.72 |
| Grounding precision (cited ids that tools returned) | 1.000 |
| Key-evidence recall | 0.88 |
| Tool calls per run | 26.9 |
| Model calls per run | 72.1 |
| Input tokens per run | 618,278 |
| of which cached | 509,568 |
| Output tokens per run | 87,884 |
| Latency per run (s) | 499 |
| Failed agent tasks per run | 0.00 |
| Outcomes | MATCH 8, PARTIAL 4, PASS 2 |

## Per scenario

| Scenario | Expected | multi-agent |
|---|---|---|
| sc-01 | bad_deploy on orders-api | MATCH |
| sc-02 | config_change on inventory-svc | MATCH |
| sc-03 | feature_flag on tax-svc | MATCH |
| sc-04 | dependency_outage on mail-relay | MATCH |
| sc-05 | resource_exhaustion on image-resizer | MATCH |
| sc-06 | quota_limit on blob-gateway | PARTIAL |
| sc-07 | certificate_expiry on bank-connector | PARTIAL |
| sc-08 | dns_failure on internal-dns | MATCH |
| sc-09 | retry_storm on api-gateway | MATCH |
| sc-10 | clock_skew on session-svc | PARTIAL |
| sc-11 | data_pipeline_failure on search-indexer | MATCH |
| sc-12 | telemetry_gap on billing-api | PARTIAL |
| sc-13 | no_incident | PASS |
| sc-14 | inconclusive | PASS |
