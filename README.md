# Incident Investigator

A self-hostable AI SRE. Give it an alert; it queries your metrics, logs, traces, deploys and Kubernetes, finds the
likely root cause, has a second agent try to knock it down, and writes a report where every fact cites the query
behind it. An example, condensed from two runs of the bundled `dev-01` incident:

```
INC-4417: CONCLUSIVE
root cause: config_change on payments-api   P=0.98
  v2.14.0 lowered the DB pool_size from 50 to 10; at normal traffic every charge
  waits 30 s for a connection, then fails.
proposed fix (dry run): config/database.yaml   pool_size: 10 -> 50
```

- **Cited evidence.** A fact is rejected unless it cites a result a tool returned in this run.
- **Independent critic.** It re-checks the evidence and can challenge or reject the cause.
- **Computed confidence.** A fixed formula scores the evidence; the model does not pick its own probability.
- **Can answer "inconclusive" or "no incident".** It does so less often than it should; see Limitations.
- **Reads, never changes.** It proposes fixes as patches in the report and never applies them.

## Quick start

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone https://github.com/AusafMo/incident-investigator && cd incident-investigator
uv run investigator up
```

This opens the console. Without an LLM key you can replay recorded investigations. To run live ones, set
`LLM_API_KEY`, `LLM_MODEL` and `LLM_BASE_URL` in `.env` (any OpenAI-compatible endpoint with tool calling), then:

```bash
uv run investigator investigate dev-01    # a bundled demo incident
```

With Docker: `cp .env.example .env && docker compose up -d`, then open http://127.0.0.1:8765.

## Use it on your systems

Set `DATA_PLANE=live`, your sources and a service catalogue in `.env`
([docs/CONNECTORS.md](docs/CONNECTORS.md)), then:

```bash
uv run investigator investigate --live --alert alert.json
```

| Source | Through |
|---|---|
| Prometheus, Loki, Tempo | Grafana MCP server |
| Kubernetes | kubernetes-mcp-server |
| Deploys and diffs | GitHub API |
| Alerts in, reports out | Alertmanager webhook, Slack |

Use read-only credentials, and read [docs/SECURITY.md](docs/SECURITY.md) before connecting production. There is also a
[Python SDK](docs/SDK.md).

## How well it works

Strict accuracy on 60 generated incidents (3 runs each) and 15 real-telemetry incidents from ITBench-Lite (2 runs
each), using DeepSeek V4.1 Flash:

| Setup | Generated | ITBench-Lite | Tokens per run |
|---|---|---|---|
| **Investigator + critic (default)** | 77% | 57% | 0.62M |
| Single investigator | 76% | 40% | 0.62M |
| Multi-agent team | 66% | 40% | 1.09M |

On generated incidents the critic makes no measurable difference. On ITBench-Lite it scored higher, but the sample is
too small to be sure. The multi-agent team cost more and did no better, so it ships only as an experiment.
[Protocol](docs/EVAL_PROTOCOL_R3.md) · [full results](docs/eval/r3-fresh-analysis.md) ·
[decision log](docs/DECISIONS.md)

## Limitations

- Alpha. Measured on simulated incidents and ITBench snapshots, not yet on live production incidents.
- About four in ten real-telemetry incidents are still not diagnosed correctly. Treat a report as a lead, not a verdict.
- Weak on false alarms: when nothing was broken or the data could not settle it, 11 of 42 generated runs were correct,
  usually because it named a cause anyway. With a real cause, 128 of 138 were correct.
- Fix proposals are dry run only: in testing, too many pointed at the wrong change to open pull requests
  ([why](docs/FIX_PROTOCOL.md)).
- Feature flags and tickets have no live connector yet. Workers scale on one host only.

## Development

```bash
uv run pytest -q    # offline, no key needed
```

[Architecture](docs/ARCHITECTURE.md) · [Self-hosting and settings](docs/SELF_HOSTING.md) ·
[Feedback and shadow mode](docs/FEEDBACK.md) · [Dataset](docs/DATASET.md)

## Authorship

Designed and directed by the author. An AI coding agent wrote most of the code.

## License

[Apache-2.0](LICENSE). `data/itbench/` is derived from
[ITBench-Lite](https://huggingface.co/datasets/ibm-research/ITBench-Lite) (Apache-2.0,
[arXiv:2502.05352](https://arxiv.org/abs/2502.05352)).
