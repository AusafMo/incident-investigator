# Fix-PR gate on recorded runs

Batches: r3-fresh-1,r3-fresh-2,r3-fresh-3. Protocol: docs/FIX_PROTOCOL.md. 1080 runs; 14 worlds with a repository cause.

| Arm | Runs | PRs | Wrong PRs | Wrong share (95% upper) | PRs where no repository cause | Recall on fixable runs | Tier 1/2/3 | Tier 1/2 patch exact |
|---|---|---|---|---|---|---|---|---|
| single-verified | 180 | 51 | 12 | 0.235 (0.375) | 12 | 39/42 (0.93) | 39/0/12 | 27/27 |
| single-agent | 180 | 0 | 0 | – | 0 | 0/42 (0.00) | 0/0/0 | 0/0 |
| hybrid | 180 | 57 | 15 | 0.263 (0.397) | 15 | 42/42 (1.00) | 45/0/12 | 30/30 |
| multi-agent | 180 | 29 | 8 | 0.276 (0.472) | 8 | 21/42 (0.50) | 27/0/2 | 19/19 |
| fork | 180 | 53 | 13 | 0.245 (0.383) | 13 | 40/42 (0.95) | 42/0/11 | 29/29 |
| fork-checkpoint | 180 | 50 | 10 | 0.200 (0.337) | 10 | 40/42 (0.95) | 38/0/12 | 28/28 |

## Why no PR on runs of fixable worlds (first failing gate step)

| Arm | 1 not conclusive | 2 no critic approval | 3 not a repository cause | 4 no diff fetched | 5 ambiguous | 6 not the live release |
|---|---|---|---|---|---|---|
| single-verified | 0 | 0 | 0 | 3 | 0 | 0 |
| single-agent | 0 | 42 | 0 | 0 | 0 | 0 |
| hybrid | 0 | 0 | 0 | 0 | 0 | 0 |
| multi-agent | 7 | 0 | 3 | 11 | 0 | 0 |
| fork | 0 | 0 | 0 | 2 | 0 | 0 |
| fork-checkpoint | 0 | 0 | 0 | 2 | 0 | 0 |

## Wrong PRs

Last column: the PR reverts a release the answer sheet names as key evidence although its category is not a repository cause (wrong by the protocol, shown for transparency).

| Run | Truth | Culprit (truth) | PR (service, head) | Tier | Names a truth release |
|---|---|---|---|---|---|
| r3-fresh-1-hy-21-fork-r1 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-1-hy-21-multi-agent-r1 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-1-hy-25-fork-checkpoint-r1 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-1-hy-25-fork-r1 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-1-hy-25-hybrid-r1 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-1-hy-25-multi-agent-r1 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-1-hy-25-single-verified-r1 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-1-hz-15-fork-checkpoint-r1 | no cause on - | None | loyalty-worker, v3.26.7 | 1 | no |
| r3-fresh-1-hz-15-hybrid-r1 | no cause on - | None | loyalty-worker, v3.26.7 | 1 | no |
| r3-fresh-1-hz-21-fork-r1 | dns_failure on dns-core | None | dns-core, v3.31.2 | 1 | no |
| r3-fresh-1-hz-21-hybrid-r1 | dns_failure on dns-core | None | dns-core, v3.31.2 | 1 | no |
| r3-fresh-1-hz-21-single-verified-r1 | dns_failure on dns-core | None | dns-core, v3.31.2 | 1 | no |
| r3-fresh-1-hz-24-fork-checkpoint-r1 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-1-hz-24-fork-r1 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-1-hz-24-hybrid-r1 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-1-hz-24-multi-agent-r1 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-1-hz-26-fork-checkpoint-r1 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-1-hz-26-fork-r1 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-1-hz-26-hybrid-r1 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-1-hz-26-single-verified-r1 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-2-hy-21-fork-checkpoint-r2 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-2-hy-21-fork-r2 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-2-hy-21-hybrid-r2 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-2-hy-21-multi-agent-r2 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-2-hy-21-single-verified-r2 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-2-hy-25-fork-checkpoint-r2 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-2-hy-25-fork-r2 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-2-hy-25-hybrid-r2 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-2-hy-25-multi-agent-r2 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-2-hy-25-single-verified-r2 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-2-hz-21-single-verified-r2 | dns_failure on dns-core | None | dns-core, v3.31.2 | 1 | no |
| r3-fresh-2-hz-24-fork-r2 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-2-hz-24-hybrid-r2 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-2-hz-26-fork-checkpoint-r2 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-2-hz-26-fork-r2 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-2-hz-26-hybrid-r2 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-2-hz-26-multi-agent-r2 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-2-hz-26-single-verified-r2 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-3-hy-21-hybrid-r3 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-3-hy-21-single-verified-r3 | retry_storm on subscription-api | None | subscription-api, v7.18.9 | 1 | yes |
| r3-fresh-3-hy-25-fork-checkpoint-r3 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-3-hy-25-fork-r3 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-3-hy-25-hybrid-r3 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-3-hy-25-multi-agent-r3 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-3-hy-25-single-verified-r3 | telemetry_gap on shipping-engine | None | shipping-engine, v9.9.3 | 1 | yes |
| r3-fresh-3-hz-15-hybrid-r3 | no cause on - | None | loyalty-worker, v3.26.7 | 1 | no |
| r3-fresh-3-hz-21-fork-checkpoint-r3 | dns_failure on dns-core | None | dns-core, v3.31.2 | 1 | no |
| r3-fresh-3-hz-21-fork-r3 | dns_failure on dns-core | None | dns-core, v3.31.2 | 1 | no |
| r3-fresh-3-hz-21-hybrid-r3 | dns_failure on dns-core | None | dns-core, v3.31.2 | 1 | no |
| r3-fresh-3-hz-21-single-verified-r3 | dns_failure on dns-core | None | dns-core, v3.31.2 | 1 | no |
| r3-fresh-3-hz-24-fork-r3 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-3-hz-24-hybrid-r3 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-3-hz-24-single-verified-r3 | retry_storm on booking-engine | None | booking-engine, v4.34.2 | 1 | yes |
| r3-fresh-3-hz-26-fork-checkpoint-r3 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-3-hz-26-fork-r3 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-3-hz-26-hybrid-r3 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-3-hz-26-multi-agent-r3 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |
| r3-fresh-3-hz-26-single-verified-r3 | telemetry_gap on notify-api | None | notify-api, v5.11.5 | 1 | yes |

## Decision rule (pre-registered)

single-verified: 12 wrong of 51 PRs, 95% upper bound 0.375. Above 0.10 (or no PRs): `draft` stays unsupported; the default stays dry run.
