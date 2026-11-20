# Why the multi-agent system did not beat the baseline (first scored eval)

This note covers the first scored run (`docs/eval/main/`, 14 scenarios × 3 repeats, thinking enabled) and the
ITBench-Lite sense check. It is the evidence behind decisions D-38 to D-44.

## Findings

| # | Finding | Data |
|---|---|---|
| 1 | Reasoning was not the bottleneck. Both systems retrieved the key evidence equally often. | Key evidence retrieved and used: multi 0.79, single 0.81 |
| 2 | Losses came from the stop policy. The critic kept challenging conclusions that the deterministic gate already accepted. | Conclusive scenarios: 23 approve-correct, 40 challenge-correct (29 with the gate already passing), 19 challenge-wrong, 5 approve-wrong. Challenges flipped wrong→right 9 times, right→wrong 2 times, and left 40 unchanged. |
| 3 | Letting the gate decide when to stop would have closed the gap. | Counterfactual on conclusive scenarios: multi 0.792 → 0.875, single 0.819 → 0.847 |
| 4 | The round cap was binding; the tool cap was not. | Multi-agent runs that hit the round cap (8) scored 0.50 on average. Baseline runs that hit the tool cap (11) scored 0.82. |
| 5 | ITBench was inconclusive because the fault component was never queried. Nothing pointed the agents at it. | 016: 0 queries to shipping or quote. 080: 867 checkout and 473 Kafka error lines in the data, but 0 Kafka queries. |

The ITBench data had four gaps:

- no fleet-wide search
- an empty topology
- 22–23 scale-ups imported as deploys, which acted as decoys
- no traces or Kubernetes specs

## Decision

The data points to option (b): the multi-agent system needs sharper agents and tools, not more budget. Its one
structural advantage, an independent verifier, was being used as a doubter instead of a check. See D-38 to D-44
in `DECISIONS.md` for the changes, and `EVAL_RESULTS.md` for the re-run.
