# Evaluation results: tune-1

| Metric | multi-agent | single-agent |
|---|---|---|
| Root-cause accuracy (mean score) | 0.67 | 1.00 |
| Accuracy, median of repeats per scenario | 0.67 | 1.00 |
| Causal-chain coverage | 0.67 | 0.83 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 |
| Key-evidence recall | 0.58 | 0.83 |
| Tool calls per run | 26.0 | 35.0 |
| Model calls per run | 64.0 | 25.0 |
| Input tokens per run | 363,459 | 285,710 |
| of which cached | 292,139 | 264,619 |
| Output tokens per run | 54,853 | 15,750 |
| Latency per run (s) | 307 | 117 |
| Failed agent tasks per run | 0.00 | 0.00 |
| Outcomes | PARTIAL 2, PASS 1 | MATCH 2, PASS 1 |

## Per scenario

| Scenario | Expected | multi-agent | single-agent |
|---|---|---|---|
| dev-01 | config_change on payments-api | PARTIAL | MATCH |
| dev-02 | schema_change on pricing-svc | PARTIAL | MATCH |
| dev-03 | inconclusive | PASS | PASS |
