# ITBench-Lite runs: multi-agent, before the impact-time fix (D-48)

| Scenario | Injected fault | Verdict | Named service | Matches fault entity | Category | Tokens | Wall (s) |
|---|---|---|---|---|---|---|---|
| itb-016 | Change: QUOTE_ADDR environment variable set to incorrect port 0000 | conclusive | frontend | no | resource_exhaustion | 646,798 | 547 |
| itb-021 | Resource: Chaos Mesh stress injecting memory pressure on valkey-cart pods | inconclusive | cart | no | resource_exhaustion | 574,326 | 604 |
| itb-034 | Configuration: Password authentication enabled on valkey-cart service without updating car | conclusive | cart | no | resource_exhaustion | 553,656 | 458 |
| itb-080 | Network: Chaos Mesh network partition blocking checkout pods from reaching Kafka | conclusive | kafka | yes | dependency_outage | 439,380 | 378 |
