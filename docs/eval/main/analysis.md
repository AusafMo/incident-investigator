# Pre-registered analysis: main

84 runs; arms: multi-agent, single-agent; delta = 0.15, alpha = 0.05 (Holm over primary contrasts).
Unit = scenario; estimate = mean paired difference; CIs from a two-level bootstrap.

## Strict accuracy (primary)

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| multi-agent − single-agent | primary | 14 | +0.000 | [-0.238, +0.238] | [-0.190, +0.190] | 1.0000 | 1.0000 | inconclusive |

## Lenient score (legacy)

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| multi-agent − single-agent | primary | 14 | -0.024 | [-0.179, +0.119] | [-0.155, +0.095] | 0.8438 | 0.8438 | inconclusive |

## Cost relative to the single agent (descriptive)

| Arm | Tokens ratio [95% CI] | Model calls ratio [95% CI] |
|---|---|---|
| multi-agent | 2.41 [2.13, 2.68] | 3.49 [3.18, 3.74] |
