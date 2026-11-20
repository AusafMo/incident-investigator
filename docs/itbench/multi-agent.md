# ITBench-Lite runs: multi-agent

| Scenario | Injected fault | Verdict | Named service | Matches fault entity | Category | Tokens | Wall (s) |
|---|---|---|---|---|---|---|---|
| itb-016 | Change: QUOTE_ADDR environment variable set to incorrect port 0000 | conclusive | shipping | yes | config_change | 1,091,961 | 682 |
| itb-021 | Resource: Chaos Mesh stress injecting memory pressure on valkey-cart pods | conclusive | valkey-cart | yes | dependency_outage | 1,649,455 | 1033 |
| itb-034 | Configuration: Password authentication enabled on valkey-cart service without updating car | inconclusive | cart | no | dependency_outage | 1,688,495 | 908 |
| itb-080 | Network: Chaos Mesh network partition blocking checkout pods from reaching Kafka | inconclusive | frontend | no | resource_exhaustion | 1,554,311 | 1105 |
