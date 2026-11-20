# ITBench-Lite (real telemetry, unscored secondary set)

## Pre-registered sample run

The scenarios were chosen by rule (docs/itbench/selection.md): ascending numbers, the first 12 that import with an
app alert and a root-cause group. itb-001 is then excluded (A7). Each arm ran each scenario once, with frozen code
and caps. Strict credit needs a conclusive verdict that names a service in the fault entity set with a matching
category class. Data: `docs/itbench/sample-itb/grades.jsonl`.

| Set | Single | Single + verifier | Hybrid | Multi-agent |
|---|---|---|---|---|
| 11 new: strict | 5 | 3 | 5 | 5 |
| 11 new: names the service the flag acts on, any verdict (excludes the trivial "flagd" floor) | 2 | 3 | 3 | 3 |
| 11 new: the same, strictly (conclusive, matching category) | 2 | 0 | 2 | 2 |
| 11 new: concluded | 5 | 7 | 8 | 8 |
| 4 contaminated (016, 021, 034, 080): strict | 3 | 2 | 2 | 1 |
| Tokens per run | 564k | 682k | 722k | 1,212k |

Two floors put these numbers in context:
- **Always answering "flagd, feature_flag"** would hit all 11 new scenarios, because all 11 are feature
  flags switched on in flagd's config. This rubric rewards naming the flag owner.
- **Naming the first alerting service** would hit none of the 16.

The imported impact time precedes the injected change in about half of the new scenarios (A6), which pushes every
arm towards rejecting the real cause on timing. **Reading:** on real telemetry no architecture is reliable, and none
is better than the others. Strictly naming the right affected service is 0-2 in 11 for every arm, while the multi-agent
system costs about twice the tokens.

---

## Development history


Real telemetry from four ITBench-Lite SRE snapshots (Apache-2.0), imported with `investigator itbench import` and
run with `investigator itbench run 16 21 34 80 --systems multi-agent,single-agent,hybrid`. There is one run per
system per scenario, and nothing was tuned on this data. A run "matches" when the service it names contains the
fault entity's service from ITBench's ground truth. Per-system tables are in [`itbench/`](./itbench/).

## Results

| Scenario | Injected fault | Multi-agent | Single agent | Hybrid |
|---|---|---|---|---|
| itb-016 | `QUOTE_ADDR` on shipping set to `quote:0000` | ✓ shipping | ✓ shipping | ✓ shipping |
| itb-021 | memory stress on valkey-cart | ✓ valkey-cart | ✓ valkey-cart | ✗ cart (inconclusive) |
| itb-034 | password auth enabled on valkey-cart, cart not updated | ✗ cart (inconclusive) | ✗ cart | ✗ cart |
| itb-080 | network partition between checkout and Kafka | ✗ frontend (inconclusive) | ✓ kafka | ✗ flagd (inconclusive) |
| **Fault service named** | | **2/4** | **3/4** | **1/4** |
| Tokens per run | | 1.09–1.69M | 0.28–0.45M | 0.43–1.08M |
| Wall time per run | | 680–1100 s | 120–210 s | 180–930 s |

The single agent was the most accurate and the cheapest on real data. That matches the scored evaluation: the
deciding step is correlating sources across one timeline, and that works best in one context.

## How the data got here

The first import found none of the four faults. Every run ended inconclusive, and correctly so, because the
evidence was not in the agents' hands. The importer was fixed in two passes, using general rules only, never the
answers:

1. **Missing data** (D-44):
   - Kubernetes object specs are now imported as versions, and a Deployment whose pod template changed becomes a
     real rollout with a diff.
   - Scale-ups are now events, not deploys; they had produced 22–23 fake deploys per scenario.
   - Topology edges come from trace parent/child spans and from client spans to known hosts. They give the
     `checkout → kafka`, `shipping → quote` and `cart → valkey-cart` paths.
   - Window spans are kept: all errors, plus 1 in 20 OK spans.
   - New tools let agents find what alerts do not point at: fleet-wide `scan_metrics` / `scan_errors`, fuzzy
     `find_services`, and Kubernetes `describe_object` / `object_changes`.
   - Result: multi-agent 1/4 (`docs/itbench/multi-agent-pre-burst.md`).
2. **A misleading impact time** (D-48):
   - In 3 of 4 snapshots a lone, routine proxy error alert fires 13–17 minutes before the incident. Taking the
     first alert as the impact start made the real change look like it came after the symptom. In 016 the agents
     found `QUOTE_ADDR → quote:0000` and correctly rejected it on timing.
   - The impact start is now the densest 10-minute alert burst, and object changes carry their real write time
     rather than the time a 5-minute snapshot saw them.

## What the misses show

All three systems had the data for every fault. The remaining misses are about how the agents reasoned:

- **itb-034 (all three systems).** The password was set inside the pod, so no spec change shows it. Even so, cart
  logs "Wasn't able to connect to redis" 67 times, and the spec and topology say the store is valkey-cart. Every
  system blamed cart. The multi-agent leader even read "cart's valkey-cart backend became unreachable" but filed
  it under cart. This is the origin-versus-symptom error, and it is the most common failure across the project.
- **itb-080 (multi-agent, hybrid).** Neither queried Kafka at all (0 of 40 tool calls each), despite the
  `checkout → kafka` edge. The multi-agent system chased the front-end symptom, and the hybrid chased flagd. The
  single agent targeted Kafka 6 times and found the broken broker metadata.
- **itb-021 (hybrid).** Its worker correctly reported valkey-cart crash-looping from 17:53. The investigator still
  spread its probability across three theories (0.18–0.21), never asked the verifier, and ran out of tool calls.
