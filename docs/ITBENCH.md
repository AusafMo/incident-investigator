# ITBench-Lite sense check (unscored)

Real telemetry from ITBench-Lite SRE snapshots (Apache-2.0), imported with `investigator itbench import`. One multi-agent run each; no tuning on this data.

| Scenario | Injected fault | Verdict | Named service | Matches fault entity | Category | Tokens | Wall (s) |
|---|---|---|---|---|---|---|---|
| itb-016 | Change: QUOTE_ADDR environment variable set to incorrect port 0000 | inconclusive | frontend | no | bad_deploy | 1,046,484 | 707 |
| itb-021 | Resource: Chaos Mesh stress injecting memory pressure on valkey-cart pods | inconclusive | load | no | demand_change | 861,688 | 633 |
| itb-034 | Configuration: Password authentication enabled on valkey-cart service without updating car | inconclusive | load | no | demand_change | 1,005,284 | 701 |
| itb-080 | Network: Chaos Mesh network partition blocking checkout pods from reaching Kafka | inconclusive | otel | no | telemetry_gap | 813,903 | 555 |

## What this shows

**No confident wrong answers.** On real telemetry the system had never seen, all four runs ended inconclusive.
The critic declined to approve weak leaders, and each report lists the evidence it lacked. That is the intended behaviour when evidence
is insufficient.

**But it found none of the four faults.** Three reasons, the first two caused by the import rather than the agents:

1. **An import artefact created a decoy.** ITBench brings the whole namespace up from zero replicas minutes before
   injecting the fault. The importer turned those scale-up events into deployment records, so every service looked
   freshly deployed just before impact, and the agents chased bad-deploy and cold-start theories.
2. **The deciding evidence was not imported.** Three faults are visible mainly in Kubernetes object specs (a wrong
   port in an environment variable, password auth enabled on a cache) or in traces (a partition between checkout and
   Kafka). Both were skipped for size: 44 MB and 460 MB per snapshot.
3. **No system context.** ITBench has no service catalogue, so the topology had no dependency edges, and the agents
   could not follow a symptom at the front end back to its origin.

A service-name bug in the importer also turned `otel-collector` into `otel` and `load-generator` into `load`. It is
fixed for future imports; these runs used the buggy names.

**What it would take.** Import scale-ups as cluster events rather than deployments. Add a Kubernetes connector for
object specs and recent spec changes. Derive dependency edges from a trace sample. The system's behaviour
(gathering evidence, refusing to over-claim) carried over to real data; what it lacked was the evidence itself.
