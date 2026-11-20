# ITBench-Lite runs: hybrid

| Scenario | Injected fault | Verdict | Named service | Matches fault entity | Category | Tokens | Wall (s) |
|---|---|---|---|---|---|---|---|
| itb-016 | Change: QUOTE_ADDR environment variable set to incorrect port 0000 | conclusive | shipping | yes | config_change | 531,046 | 184 |
| itb-021 | Resource: Chaos Mesh stress injecting memory pressure on valkey-cart pods | inconclusive | cart | no | bad_deploy | 497,304 | 354 |
| itb-034 | Configuration: Password authentication enabled on valkey-cart service without updating car | conclusive | cart | no | resource_exhaustion | 429,068 | 274 |
| itb-080 | Network: Chaos Mesh network partition blocking checkout pods from reaching Kafka | inconclusive | flagd | no | dependency_outage | 1,076,122 | 930 |
