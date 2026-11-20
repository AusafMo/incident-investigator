# Pre-registered analysis: sample-hx

240 runs; arms: hybrid, multi-agent, single-agent, single-verified; delta = 0.15, alpha = 0.05 (Holm over primary contrasts).
Unit = scenario; estimate = mean paired difference; CIs from a two-level bootstrap.

## Strict accuracy (primary)

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| single-verified − single-agent | primary | 30 | +0.050 | [-0.083, +0.183] | [-0.067, +0.167] | 0.6232 | 1.0000 | inconclusive |
| hybrid − single-agent | primary | 30 | +0.000 | [-0.167, +0.167] | [-0.133, +0.150] | 1.0000 | 1.0000 | equivalent |
| multi-agent − single-agent | primary | 30 | -0.050 | [-0.217, +0.100] | [-0.183, +0.083] | 0.6368 | 1.0000 | inconclusive |
| hybrid − single-verified | secondary | 30 | -0.050 | [-0.217, +0.100] | [-0.183, +0.067] | 0.6367 | 0.6367 | exploratory |
| multi-agent − hybrid | secondary | 30 | -0.050 | [-0.217, +0.100] | [-0.183, +0.083] | 0.6362 | 0.6362 | exploratory |

## Calibrated score

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| single-verified − single-agent | primary | 30 | +0.079 | [-0.113, +0.279] | [-0.083, +0.250] | 0.4372 | 1.0000 | inconclusive |
| hybrid − single-agent | primary | 30 | +0.079 | [-0.121, +0.300] | [-0.092, +0.263] | 0.4691 | 1.0000 | inconclusive |
| multi-agent − single-agent | primary | 30 | -0.033 | [-0.233, +0.175] | [-0.200, +0.142] | 0.7601 | 1.0000 | inconclusive |
| hybrid − single-verified | secondary | 30 | +0.000 | [-0.150, +0.163] | [-0.129, +0.133] | 1.0000 | 1.0000 | exploratory |
| multi-agent − hybrid | secondary | 30 | -0.113 | [-0.317, +0.062] | [-0.279, +0.042] | 0.2179 | 0.2179 | exploratory |

## Lenient score (legacy)

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| single-verified − single-agent | primary | 30 | +0.058 | [-0.075, +0.200] | [-0.050, +0.175] | 0.4381 | 1.0000 | inconclusive |
| hybrid − single-agent | primary | 30 | +0.033 | [-0.117, +0.183] | [-0.092, +0.167] | 0.7327 | 1.0000 | inconclusive |
| multi-agent − single-agent | primary | 30 | -0.025 | [-0.158, +0.108] | [-0.133, +0.083] | 0.7845 | 1.0000 | equivalent |
| hybrid − single-verified | secondary | 30 | -0.025 | [-0.150, +0.092] | [-0.125, +0.075] | 0.7686 | 0.7686 | exploratory |
| multi-agent − hybrid | secondary | 30 | -0.058 | [-0.200, +0.075] | [-0.175, +0.050] | 0.4288 | 0.4288 | exploratory |

## Cost relative to the single agent (descriptive)

| Arm | Tokens ratio [95% CI] | Model calls ratio [95% CI] |
|---|---|---|
| hybrid | 1.15 [1.04, 1.25] | 1.44 [1.33, 1.55] |
| multi-agent | 1.75 [1.55, 1.97] | 2.67 [2.42, 2.92] |
| single-verified | 1.05 [0.95, 1.16] | 1.21 [1.12, 1.30] |
