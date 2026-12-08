# Evaluation results: smoke-fork

| Metric | fork | single-verified |
|---|---|---|
| Root-cause accuracy (mean score) | 1.00 | 1.00 |
| Accuracy, median of repeats per scenario | 1.00 | 1.00 |
| Strict accuracy (MATCH or PASS only) | 1.00 | 1.00 |
| Calibrated score (confident wrong = -0.5) | 1.00 | 1.00 |
| Confident wrong, share of runs | 0.00 | 0.00 |
| Crashed runs | 0 | 0 |
| Runs stopped by a budget cap | 0 | 0 |
| Causal-chain coverage | 1.00 | 1.00 |
| Grounding precision (cited ids that tools returned) | 1.000 | 1.000 |
| Key-evidence recall | 1.00 | 1.00 |
| Tool calls per run | 51.0 | 37.0 |
| Model calls per run | 31.0 | 31.0 |
| Input tokens per run | 490,412 | 454,926 |
| of which cached | 444,288 | 414,208 |
| Output tokens per run | 35,259 | 18,307 |
| Latency per run (s) | 191 | 106 |
| Failed agent tasks per run | 0.00 | 0.00 |
| Outcomes (pre-registered) | MATCH 1 | MATCH 1 |
| Outcomes (legacy) | MATCH 1 | MATCH 1 |

## Per scenario

| Scenario | Expected | fork | single-verified |
|---|---|---|---|
| hx-01 | config_change on metering-api | MATCH | MATCH |
