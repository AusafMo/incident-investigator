# ITBench-Lite runs: single-agent

| Scenario | Injected fault | Verdict | Named service | Matches fault entity | Category | Tokens | Wall (s) |
|---|---|---|---|---|---|---|---|
| itb-016 | Change: QUOTE_ADDR environment variable set to incorrect port 0000 | conclusive | shipping | yes | config_change | 281,092 | 122 |
| itb-021 | Resource: Chaos Mesh stress injecting memory pressure on valkey-cart pods | conclusive | valkey-cart | yes | resource_exhaustion | 451,714 | 211 |
| itb-034 | Configuration: Password authentication enabled on valkey-cart service without updating car | conclusive | cart | no | bad_deploy | 298,563 | 149 |
| itb-080 | Network: Chaos Mesh network partition blocking checkout pods from reaching Kafka | conclusive | kafka | yes | dependency_outage | 321,494 | 141 |
