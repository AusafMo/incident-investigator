# Pre-registered analysis: r3-fresh-1 + r3-fresh-2 + r3-fresh-3

1080 runs; arms: fork, fork-checkpoint, hybrid, multi-agent, single-agent, single-verified; delta = 0.15, alpha = 0.05 (Holm over primary contrasts).
Unit = scenario; estimate = mean paired difference; CIs from a two-level bootstrap.

## Strict accuracy (primary)

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| single-verified − single-agent | primary | 60 | +0.011 | [-0.072, +0.094] | [-0.061, +0.083] | 0.8895 | 1.0000 | equivalent |
| hybrid − single-agent | primary | 60 | -0.044 | [-0.128, +0.033] | [-0.111, +0.022] | 0.2856 | 1.0000 | equivalent |
| multi-agent − single-agent | primary | 60 | -0.106 | [-0.228, +0.017] | [-0.206, -0.006] | 0.0789 | 0.3943 | inconclusive |
| fork − single-agent | primary | 60 | +0.017 | [-0.067, +0.100] | [-0.050, +0.083] | 0.7669 | 1.0000 | equivalent |
| fork-checkpoint − single-agent | primary | 60 | +0.022 | [-0.056, +0.100] | [-0.039, +0.083] | 0.6151 | 1.0000 | equivalent |
| hybrid − single-verified | secondary | 60 | -0.056 | [-0.128, +0.017] | [-0.117, +0.006] | 0.0873 | 0.0873 | exploratory |
| multi-agent − single-verified | secondary | 60 | -0.117 | [-0.217, -0.022] | [-0.200, -0.033] | 0.0084 | 0.0084 | exploratory |
| fork − single-verified | secondary | 60 | +0.006 | [-0.067, +0.072] | [-0.056, +0.061] | 1.0000 | 1.0000 | exploratory |
| fork-checkpoint − single-verified | secondary | 60 | +0.011 | [-0.056, +0.083] | [-0.044, +0.067] | 0.8410 | 0.8410 | exploratory |
| fork − fork-checkpoint | secondary | 60 | -0.006 | [-0.083, +0.072] | [-0.072, +0.061] | 1.0000 | 1.0000 | exploratory |

## Calibrated score

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| single-verified − single-agent | primary | 60 | +0.007 | [-0.104, +0.122] | [-0.085, +0.103] | 0.9193 | 1.0000 | equivalent |
| hybrid − single-agent | primary | 60 | -0.058 | [-0.169, +0.053] | [-0.151, +0.033] | 0.2435 | 1.0000 | inconclusive |
| multi-agent − single-agent | primary | 60 | -0.057 | [-0.215, +0.106] | [-0.186, +0.075] | 0.4702 | 1.0000 | inconclusive |
| fork − single-agent | primary | 60 | +0.003 | [-0.103, +0.111] | [-0.086, +0.090] | 0.9799 | 1.0000 | equivalent |
| fork-checkpoint − single-agent | primary | 60 | +0.025 | [-0.071, +0.129] | [-0.057, +0.110] | 0.6099 | 1.0000 | equivalent |
| hybrid − single-verified | secondary | 60 | -0.065 | [-0.157, +0.022] | [-0.139, +0.007] | 0.0620 | 0.0620 | exploratory |
| multi-agent − single-verified | secondary | 60 | -0.064 | [-0.189, +0.060] | [-0.168, +0.039] | 0.2685 | 0.2685 | exploratory |
| fork − single-verified | secondary | 60 | -0.004 | [-0.092, +0.079] | [-0.079, +0.068] | 0.9472 | 0.9472 | exploratory |
| fork-checkpoint − single-verified | secondary | 60 | +0.018 | [-0.068, +0.110] | [-0.053, +0.093] | 0.6782 | 0.6782 | exploratory |
| fork − fork-checkpoint | secondary | 60 | -0.022 | [-0.122, +0.072] | [-0.106, +0.060] | 0.6221 | 0.6221 | exploratory |

## Lenient score (legacy)

| Contrast | Kind | Scenarios | Estimate | 95% CI | 90% CI | p | p (Holm) | Decision |
|---|---|---|---|---|---|---|---|---|
| single-verified − single-agent | primary | 60 | +0.003 | [-0.075, +0.081] | [-0.061, +0.069] | 1.0000 | 1.0000 | equivalent |
| hybrid − single-agent | primary | 60 | -0.036 | [-0.108, +0.036] | [-0.097, +0.022] | 0.3027 | 1.0000 | equivalent |
| multi-agent − single-agent | primary | 60 | -0.050 | [-0.153, +0.056] | [-0.139, +0.039] | 0.3585 | 1.0000 | equivalent |
| fork − single-agent | primary | 60 | +0.008 | [-0.061, +0.081] | [-0.050, +0.067] | 0.8661 | 1.0000 | equivalent |
| fork-checkpoint − single-agent | primary | 60 | +0.017 | [-0.050, +0.086] | [-0.039, +0.072] | 0.6631 | 1.0000 | equivalent |
| hybrid − single-verified | secondary | 60 | -0.039 | [-0.100, +0.019] | [-0.089, +0.011] | 0.1172 | 0.1172 | exploratory |
| multi-agent − single-verified | secondary | 60 | -0.053 | [-0.131, +0.028] | [-0.119, +0.011] | 0.1588 | 0.1588 | exploratory |
| fork − single-verified | secondary | 60 | +0.006 | [-0.056, +0.064] | [-0.047, +0.056] | 0.9152 | 0.9152 | exploratory |
| fork-checkpoint − single-verified | secondary | 60 | +0.014 | [-0.044, +0.078] | [-0.033, +0.067] | 0.6715 | 0.6715 | exploratory |
| fork − fork-checkpoint | secondary | 60 | -0.008 | [-0.075, +0.058] | [-0.067, +0.044] | 0.8485 | 0.8485 | exploratory |

## Cost relative to the single agent (descriptive)

| Arm | Tokens ratio [95% CI] | Model calls ratio [95% CI] |
|---|---|---|
| fork | 1.28 [1.22, 1.35] | 1.48 [1.42, 1.53] |
| fork-checkpoint | 0.91 [0.84, 0.98] | 1.08 [1.02, 1.14] |
| hybrid | 1.19 [1.13, 1.26] | 1.39 [1.32, 1.45] |
| multi-agent | 1.75 [1.60, 1.91] | 2.65 [2.46, 2.83] |
| single-verified | 1.00 [0.94, 1.07] | 1.14 [1.09, 1.20] |

Tokens (input + output, crashes excluded), fork-checkpoint / single-verified: 0.91 [0.85, 0.98].

## Strict accuracy by subset (exploratory, unadjusted)

| Subset | Contrast | Scenarios | Estimate | 95% CI |
|---|---|---|---|---|
| conclusive truths | single-verified − single-agent | 46 | -0.007 | [-0.072, +0.058] |
| conclusive truths | hybrid − single-agent | 46 | -0.072 | [-0.152, -0.000] |
| conclusive truths | multi-agent − single-agent | 46 | -0.196 | [-0.319, -0.080] |
| conclusive truths | fork − single-agent | 46 | -0.000 | [-0.065, +0.072] |
| conclusive truths | fork-checkpoint − single-agent | 46 | -0.007 | [-0.072, +0.058] |
| conclusive truths | hybrid − single-verified | 46 | -0.065 | [-0.145, +0.007] |
| conclusive truths | multi-agent − single-verified | 46 | -0.188 | [-0.297, -0.087] |
| conclusive truths | fork − single-verified | 46 | +0.007 | [-0.058, +0.072] |
| conclusive truths | fork-checkpoint − single-verified | 46 | -0.000 | [-0.058, +0.058] |
| conclusive truths | fork − fork-checkpoint | 46 | +0.007 | [-0.065, +0.080] |
| inconclusive or no-incident truths | single-verified − single-agent | 14 | +0.071 | [-0.214, +0.357] |
| inconclusive or no-incident truths | hybrid − single-agent | 14 | +0.048 | [-0.190, +0.286] |
| inconclusive or no-incident truths | multi-agent − single-agent | 14 | +0.191 | [-0.095, +0.476] |
| inconclusive or no-incident truths | fork − single-agent | 14 | +0.071 | [-0.190, +0.333] |
| inconclusive or no-incident truths | fork-checkpoint − single-agent | 14 | +0.119 | [-0.095, +0.357] |
| inconclusive or no-incident truths | hybrid − single-verified | 14 | -0.024 | [-0.214, +0.167] |
| inconclusive or no-incident truths | multi-agent − single-verified | 14 | +0.119 | [-0.048, +0.310] |
| inconclusive or no-incident truths | fork − single-verified | 14 | -0.000 | [-0.214, +0.190] |
| inconclusive or no-incident truths | fork-checkpoint − single-verified | 14 | +0.048 | [-0.167, +0.286] |
| inconclusive or no-incident truths | fork − fork-checkpoint | 14 | -0.048 | [-0.286, +0.167] |

## Floors (strict accuracy of a trivial policy)

| Policy | Strict |
|---|---|
| always inconclusive, naming the missing source | 0.100 |
| always no incident | 0.133 |

