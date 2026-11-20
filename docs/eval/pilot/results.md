# Evaluation results: pilot

| Metric | hybrid | multi-agent | single-agent | single-verified |
|---|---|---|---|---|
| Root-cause accuracy (mean score) | 1.00 | 0.75 | 1.00 | 1.00 |
| Accuracy, median of repeats per scenario | 1.00 | 0.75 | 1.00 | 1.00 |
| Strict accuracy (MATCH or PASS only) | 1.00 | 0.50 | 1.00 | 1.00 |
| Calibrated score (confident wrong = -0.5) | 1.00 | 0.25 | 1.00 | 1.00 |
| Confident wrong, share of runs | 0.00 | 0.50 | 0.00 | 0.00 |
| Crashed runs | 0 | 0 | 0 | 0 |
| Runs stopped by a budget cap | 0 | 0 | 0 | 0 |
| Causal-chain coverage | 1.00 | 0.83 | 1.00 | 1.00 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 | 1.000 | 1.000 |
| Key-evidence recall | 1.00 | 0.75 | 0.75 | 0.75 |
| Tool calls per run | 32.0 | 19.5 | 30.5 | 24.5 |
| Model calls per run | 28.0 | 46.0 | 22.5 | 23.5 |
| Input tokens per run | 301,610 | 355,254 | 272,551 | 269,183 |
| of which cached | 271,296 | 290,368 | 250,880 | 241,280 |
| Output tokens per run | 28,290 | 48,050 | 15,652 | 29,016 |
| Latency per run (s) | 189 | 256 | 110 | 195 |
| Failed agent tasks per run | 0.00 | 0.00 | 0.00 | 0.00 |
| Outcomes (pre-registered) | MATCH 2 | MATCH 1, MISMATCH 1 | MATCH 2 | MATCH 2 |
| Outcomes (legacy) | MATCH 2 | MATCH 1, PARTIAL 1 | MATCH 2 | MATCH 2 |

## Per scenario

| Scenario | Expected | hybrid | multi-agent | single-agent | single-verified |
|---|---|---|---|---|---|
| sx-02 | config_change on inventory-svc | MATCH | MATCH | MATCH | MATCH |
| sx-09 | retry_storm on api-gateway | MATCH | PARTIAL | MATCH | MATCH |
