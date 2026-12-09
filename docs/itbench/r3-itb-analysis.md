# Pre-registered analysis: r3-itb-1 + r3-itb-2

180 runs; arms: fork, fork-checkpoint, hybrid, multi-agent, single-agent, single-verified; delta = 0.15, alpha = 0.05 (Holm over primary contrasts).
Unit = scenario; estimate = mean paired difference; CIs from a two-level bootstrap.

## Strict accuracy (primary)

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| single-verified − single-agent | primary | 15 | +0.167 | [+0.000, +0.333] | [+0.033, +0.333] | 0.0625 | 0.3125 | inconclusive |
| hybrid − single-agent | primary | 15 | +0.133 | [-0.100, +0.367] | [-0.067, +0.333] | 0.4062 | 1.0000 | inconclusive |
| multi-agent − single-agent | primary | 15 | +0.000 | [-0.233, +0.233] | [-0.200, +0.200] | 1.0000 | 1.0000 | inconclusive |
| fork − single-agent | primary | 15 | -0.033 | [-0.267, +0.167] | [-0.233, +0.133] | 1.0000 | 1.0000 | inconclusive |
| fork-checkpoint − single-agent | primary | 15 | +0.067 | [-0.133, +0.267] | [-0.100, +0.233] | 0.6875 | 1.0000 | inconclusive |
| hybrid − single-verified | secondary | 15 | -0.033 | [-0.233, +0.133] | [-0.200, +0.133] | 1.0000 | 1.0000 | exploratory |
| multi-agent − single-verified | secondary | 15 | -0.167 | [-0.400, +0.067] | [-0.367, +0.033] | 0.1875 | 0.1875 | exploratory |
| fork − single-verified | secondary | 15 | -0.200 | [-0.467, +0.033] | [-0.400, +0.000] | 0.1875 | 0.1875 | exploratory |
| fork-checkpoint − single-verified | secondary | 15 | -0.100 | [-0.300, +0.100] | [-0.267, +0.067] | 0.5000 | 0.5000 | exploratory |
| fork − fork-checkpoint | secondary | 15 | -0.100 | [-0.300, +0.067] | [-0.267, +0.067] | 0.5000 | 0.5000 | exploratory |

## Lenient score (legacy)

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| single-verified − single-agent | primary | 15 | +0.167 | [+0.000, +0.333] | [+0.033, +0.300] | 0.0625 | 0.3125 | inconclusive |
| hybrid − single-agent | primary | 15 | +0.133 | [-0.100, +0.367] | [-0.067, +0.333] | 0.4062 | 1.0000 | inconclusive |
| multi-agent − single-agent | primary | 15 | +0.000 | [-0.233, +0.233] | [-0.200, +0.200] | 1.0000 | 1.0000 | inconclusive |
| fork − single-agent | primary | 15 | -0.033 | [-0.267, +0.167] | [-0.233, +0.133] | 1.0000 | 1.0000 | inconclusive |
| fork-checkpoint − single-agent | primary | 15 | +0.067 | [-0.133, +0.267] | [-0.100, +0.233] | 0.6875 | 1.0000 | inconclusive |
| hybrid − single-verified | secondary | 15 | -0.033 | [-0.233, +0.167] | [-0.200, +0.133] | 1.0000 | 1.0000 | exploratory |
| multi-agent − single-verified | secondary | 15 | -0.167 | [-0.400, +0.067] | [-0.367, +0.033] | 0.1875 | 0.1875 | exploratory |
| fork − single-verified | secondary | 15 | -0.200 | [-0.433, +0.033] | [-0.400, +0.000] | 0.1875 | 0.1875 | exploratory |
| fork-checkpoint − single-verified | secondary | 15 | -0.100 | [-0.300, +0.100] | [-0.267, +0.067] | 0.5000 | 0.5000 | exploratory |
| fork − fork-checkpoint | secondary | 15 | -0.100 | [-0.300, +0.100] | [-0.267, +0.067] | 0.5000 | 0.5000 | exploratory |

## Cost relative to the single agent (descriptive)

| Arm | Tokens ratio [95% CI] | Model calls ratio [95% CI] |
|---|---|---|
| fork | 1.25 [1.12, 1.39] | n/a |
| fork-checkpoint | 1.09 [0.94, 1.24] | n/a |
| hybrid | 1.17 [1.05, 1.29] | n/a |
| multi-agent | 1.54 [1.26, 1.86] | n/a |
| single-verified | 1.09 [1.00, 1.19] | n/a |

Tokens (input + output, crashes excluded), fork-checkpoint / single-verified: 1.00 [0.87, 1.14].

## Strict accuracy by subset (exploratory, unadjusted)

| Subset | Contrast | Scenarios | Estimate | 95% CI |
|---|---|---|---|---|
| new ITBench scenarios | single-verified − single-agent | 11 | +0.136 | [-0.045, +0.318] |
| new ITBench scenarios | hybrid − single-agent | 11 | +0.045 | [-0.227, +0.318] |
| new ITBench scenarios | multi-agent − single-agent | 11 | +0.000 | [-0.318, +0.318] |
| new ITBench scenarios | fork − single-agent | 11 | -0.045 | [-0.318, +0.182] |
| new ITBench scenarios | fork-checkpoint − single-agent | 11 | +0.000 | [-0.227, +0.227] |
| new ITBench scenarios | hybrid − single-verified | 11 | -0.091 | [-0.318, +0.136] |
| new ITBench scenarios | multi-agent − single-verified | 11 | -0.136 | [-0.409, +0.136] |
| new ITBench scenarios | fork − single-verified | 11 | -0.182 | [-0.455, +0.091] |
| new ITBench scenarios | fork-checkpoint − single-verified | 11 | -0.136 | [-0.409, +0.136] |
| new ITBench scenarios | fork − fork-checkpoint | 11 | -0.045 | [-0.227, +0.136] |
| contaminated ITBench scenarios | single-verified − single-agent | 4 | +0.250 | [+0.000, +0.625] |
| contaminated ITBench scenarios | hybrid − single-agent | 4 | +0.375 | [+0.000, +0.750] |
| contaminated ITBench scenarios | multi-agent − single-agent | 4 | +0.000 | [-0.250, +0.250] |
| contaminated ITBench scenarios | fork − single-agent | 4 | +0.000 | [-0.375, +0.375] |
| contaminated ITBench scenarios | fork-checkpoint − single-agent | 4 | +0.250 | [+0.000, +0.625] |
| contaminated ITBench scenarios | hybrid − single-verified | 4 | +0.125 | [+0.000, +0.500] |
| contaminated ITBench scenarios | multi-agent − single-verified | 4 | -0.250 | [-0.625, +0.000] |
| contaminated ITBench scenarios | fork − single-verified | 4 | -0.250 | [-0.750, +0.250] |
| contaminated ITBench scenarios | fork-checkpoint − single-verified | 4 | +0.000 | [-0.250, +0.250] |
| contaminated ITBench scenarios | fork − fork-checkpoint | 4 | -0.250 | [-0.750, +0.250] |

## Floors (strict accuracy of a trivial policy)

| Policy | Strict |
|---|---|
| name the first alerting service | 0.000 |
| always 'flagd, feature_flag, conclusive' | 0.733 |

