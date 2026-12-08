# Connectors: investigating real systems

By default the investigator runs against simulated worlds (`DATA_PLANE=simulated`). With `DATA_PLANE=live` it
reads your real telemetry and cluster through the official MCP servers, plus a small GitHub REST client:

| Agent tools | Source | Backend |
|---|---|---|
| `query_metrics`, `scan_metrics` | metrics | Prometheus via [grafana/mcp-grafana](https://github.com/grafana/mcp-grafana) |
| `search_logs`, `scan_errors` | logs | Loki via mcp-grafana |
| `search_traces` | traces | Tempo via mcp-grafana |
| `describe_object`, `object_changes` | kubernetes | [containers/kubernetes-mcp-server](https://github.com/containers/kubernetes-mcp-server) |
| `list_deploys`, `get_diff` | deploys | GitHub REST (deployments and compare) |
| `get_system_context`, `search_incidents` | context, history | the service catalogue and the knowledge base |
| `web_search` | web | Firecrawl MCP (only if `FIRECRAWL_API_KEY` is set) |

The agent tools, their arguments and their result envelopes are the same in both modes, so prompts and the
investigation workflow do not change. Fleet scans run as one aggregated query in the backend (a PromQL
`avg_over_time` per series, a LogQL `count_over_time` by service) rather than fetching every series.

**A source that is not configured disappears.** Its tools are not offered to any agent, prompts stop mentioning
them, and the missing-evidence check does not ask for them. Feature flags and tickets have no live backend yet,
so they are always absent in live mode. Each run records the tools it had and the credential checks in
`runs/<id>/sources.json`.

## Configuration

All settings are environment variables (or `.env` entries).

### Data plane

| Variable | Default | Meaning |
|---|---|---|
| `DATA_PLANE` | `simulated` | `live` to investigate real systems. |
| `SIMULATED_VIA_MCP` | `false` | Simulated runs only: serve metrics, logs, traces and Kubernetes through in-process fakes of the two MCP servers, so the MCP code path runs end to end with no infrastructure. |
| `SERVICES_FILE` | unset | Service catalogue, see [below](#service-catalogue). |
| `MCP_TIMEOUT` | `30` | Seconds allowed for one MCP tool call. Calls are retried on transient errors behind a circuit breaker. |
| `INGEST_DELAY_SECONDS` | `60` | Live sources: window bounds later than now minus this are pulled back to it, see [below](#re-runs-reproduce). |

### Grafana (metrics, logs, traces)

Either point at a running mcp-grafana over streamable HTTP, or give a command that starts it over stdio.

| Variable | Meaning |
|---|---|
| `GRAFANA_MCP_URL` | URL of a running server, e.g. `http://127.0.0.1:8000/mcp`. |
| `GRAFANA_MCP_TOKEN` | Sent as `Authorization: Bearer` to that server (mcp-grafana's `MCP_GRAFANA_SERVER_TOKEN`). |
| `GRAFANA_MCP_COMMAND` | Command that starts the server over stdio, e.g. `mcp-grafana` or `docker run --rm -i -e GRAFANA_URL -e GRAFANA_SERVICE_ACCOUNT_TOKEN grafana/mcp-grafana:2.6.0`. The read-only flags are appended. |
| `GRAFANA_URL`, `GRAFANA_SERVICE_ACCOUNT_TOKEN` | Passed to the stdio-launched server only. Use a Viewer token. |
| `GRAFANA_SOURCES` | `metrics,logs,traces` by default. Drop `traces` if you have no Tempo datasource. |
| `GRAFANA_PROMETHEUS_UID`, `GRAFANA_LOKI_UID`, `GRAFANA_TEMPO_UID` | Datasource UIDs. Unset: the first datasource of that type. |
| `SERVICE_LABEL` | Label naming the service in Prometheus and Loki (default `service`). |
| `LOG_LEVEL_LABEL` | Loki label holding the log level (default `level`). |
| `TRACE_SERVICE_ATTRIBUTE` | Tempo attribute naming the service (default `resource.service.name`). |
| `MAX_LOG_LINES` | Lines per Loki query (default 100). Match mcp-grafana's `--max-loki-log-limit`; results cut by that cap are marked partial. |

### Kubernetes

| Variable | Meaning |
|---|---|
| `KUBERNETES_MCP_URL` | URL of a running kubernetes-mcp-server, e.g. `http://127.0.0.1:8080/mcp`. |
| `KUBERNETES_MCP_COMMAND` | Command that starts it over stdio, e.g. `kubernetes-mcp-server`. The investigator writes its read-only TOML config (`read_only = true`, core tools, Secrets denied) and passes `--config`. |
| `KUBECONFIG` | The kubeconfig the server uses. Also used for the startup permission check; with `KUBERNETES_MCP_URL` it is required, because without it the server's permissions cannot be checked. |
| `KUBERNETES_NAMESPACE` | Namespace to read (default `default`). |

`object_changes` comes from Deployment rollouts only (ReplicaSet revisions, diffing the pod template). The
Kubernetes API keeps no history for ConfigMaps or other objects, so the tool always returns a partial result
saying so. For those, `describe_object` shows the current state.

### GitHub (deploys and diffs)

| Variable | Meaning |
|---|---|
| `GITHUB_TOKEN` | Read-only token, see [below](#github-a-read-only-fine-grained-token). |
| `GITHUB_API_URL` | Default `https://api.github.com`; set it for GitHub Enterprise Server. |

Only services with a `repo` in the catalogue get deploy history.

### Service catalogue

`SERVICES_FILE` points at a YAML catalogue of your services: owner, tier, repo, dependencies, namespace, SLO,
runbook, baselines, and the name each telemetry source uses for the service. Copy
[`services.example.yaml`](../services.example.yaml). The catalogue feeds `get_system_context`, the service
names agents see (source labels are mapped to catalogue names in every result), and the repos for GitHub.
Without it the investigator still runs, using whatever service names the sources report.

### Re-runs reproduce

Before the verifier may approve a cause, the critic re-runs the queries behind the strongest evidence and
requires the same content-hashed evidence id (decision D-51). Against a live source, a window that reaches the
present would gain points and log lines between the two runs and never reproduce. So every windowed live query
(metrics, logs, traces, both scans, Kubernetes rollouts, GitHub deployments) settles its window when it is first
run: any bound later than `now - INGEST_DELAY_SECONDS` is pulled back to that instant, in whole seconds, and the
settled bounds are what the run records and what a re-run asks for. Data that arrives within the delay of its
timestamp therefore cannot change a past answer. Raise the delay if your pipeline lags more than a minute.

Settling keeps late data out of a past window; it cannot stop what a window returns from changing at the source.
These still diverge on re-run, and the re-check then blocks approval as it should:

- a GitHub deployment whose status changed since (in progress, then failed);
- a trace that started in the window and is still gaining spans, or a trace search that hit its limit and returns
  a different set of traces;
- `object_changes` after Kubernetes has garbage-collected an old ReplicaSet (`revisionHistoryLimit`);
- tools with no window (`describe_object`, `list_metrics`), which report current state;
- a backend that rewrites data it already served.

A window that lies entirely within the delay (for example, the last 30 seconds) settles to zero length and returns
no data; the bounds the run records show the settled window.

## Read-only, enforced in layers

The investigator only ever reads. That is enforced at four levels, and the last one is the one to rely on:

1. **Agent tools.** No agent tool writes. Model-supplied values are quoted into queries, never pasted raw.
2. **Tool allowlist.** Each MCP connection may call only the tools it needs (`query_prometheus`,
   `query_loki_logs`, `resources_get`, ...); any other call is refused before it leaves the process.
3. **MCP server flags.** mcp-grafana runs with `--disable-write` and `--enabled-tools
   prometheus,loki,tempo,datasource,api`; kubernetes-mcp-server runs with `read_only = true` and Secrets in
   `denied_resources`. The `api` group is there only for the permission check below and is GET-only under
   `--disable-write`.
4. **Platform permissions.** Each credential is read-only at the source, so even a compromised process cannot
   change anything:

### Grafana: a Viewer service account

In Grafana: Administration > Users and access > Service accounts > Add service account, role **Viewer**, then
add a token. Use it as `GRAFANA_SERVICE_ACCOUNT_TOKEN` (stdio) or give it to your mcp-grafana deployment
(`GRAFANA_SERVICE_ACCOUNT_TOKEN` or `GRAFANA_SERVICE_ACCOUNT_TOKEN_FILE`). Viewers can query datasources and
cannot change dashboards, alerts, datasources or users. With Grafana's data source permissions you can narrow it
further to the three datasources it needs.

### Kubernetes: the built-in `view` ClusterRole

[`deploy/kubernetes/rbac.yaml`](../deploy/kubernetes/rbac.yaml) creates a ServiceAccount bound to `view` in one
namespace, with the commands to build a kubeconfig for it. `view` reads Deployments, ReplicaSets, Pods,
ConfigMaps and Events, and cannot write anything or read Secrets.

### GitHub: a read-only fine-grained token

Create a fine-grained personal access token (Settings > Developer settings > Fine-grained tokens) limited to
the repos in your catalogue, with repository permissions **Contents: Read-only**, **Deployments: Read-only** and
**Metadata: Read-only**, and nothing else. A classic token works only with no scopes (public repos) or `read:`
scopes.

### Startup checks (fail closed)

Before a live run starts, each configured source's credential is checked for what it can actually do:

| Source | Check | Refused when |
|---|---|---|
| Grafana | `GET /api/access-control/user/permissions` through mcp-grafana | any action other than read, list, get, query, access, explore, search, view or watch |
| Kubernetes | `SelfSubjectAccessReview` with the official `kubernetes` client and `KUBECONFIG` | the identity may create, update, patch or delete Deployments, Pods or ConfigMaps, or get Secrets, in `KUBERNETES_NAMESPACE` |
| GitHub | classic token: the `X-OAuth-Scopes` header. Fine-grained token: an empty `POST` to `/repos/<repo>/deployments` and `/repos/<repo>/git/refs` on the first catalogue repo | any non-`read:` scope, or a probe answered 422 (the token may write; GitHub only rejected the empty body). 403 or 404 means read-only. The empty body is always invalid, so nothing is ever created. |

A source whose credential can write, **or whose permissions cannot be determined**, is refused: the reason is
logged, its tools disappear from the run, and the investigation continues with the remaining sources. To keep
such a source anyway, set `ALLOW_WRITE_CREDENTIALS=true`; every run then logs a loud warning naming the source
and what it may do. Agents still only call read-only tools, but the credential is no longer a safety net.

### Secrets stay out of the model's reach

- Tokens are read from the environment and passed only to the MCP server process (stdio: its environment,
  which otherwise inherits only a minimal allowlist such as `PATH` and `HOME`) or as a header to its URL. They
  never appear in prompts or in any agent's tools or arguments.
- Errors from a source reach agents as the server's own error message, cut to 300 characters; failed
  credential checks are logged as one short line. Neither includes request headers or environment.
- A test runs a full live investigation and scans every file it writes (events, transcripts, report,
  `sources.json`) for the configured secret values.

## Alertmanager webhook

The console can start an investigation for each firing alert group. Set:

| Variable | Default | Meaning |
|---|---|---|
| `ALERTMANAGER_TOKEN` | unset | Bearer token Alertmanager must send. Unset: the endpoint answers 404. |
| `ALERTMANAGER_MAX_CONCURRENT` | `2` | Investigations started by alerts that may run at once. |

`DATA_PLANE=live` and an LLM (`LLM_API_KEY`, `LLM_MODEL`) are required. In Alertmanager:

```yaml
receivers:
  - name: investigator
    webhook_configs:
      - url: https://investigator.example.com/api/alertmanager
        send_resolved: false
        http_config:
          authorization:
            type: Bearer
            credentials_file: /etc/alertmanager/investigator-token
```

`POST /api/alertmanager` is **protected by its own token, not the console's**: it is exempt from
`CONSOLE_AUTH_*`, and `ALERTMANAGER_TOKEN` opens nothing else. Use a different value for each.

Behaviour:

- A firing group becomes one incident: severity from the `severity` label (critical: SEV2, warning: SEV3,
  info: SEV4), impact start from the earliest `startsAt`, affected services from the `SERVICE_LABEL` label of
  each alert mapped through the catalogue, and title and description from the annotations (length-capped).
- Resolved groups, and groups with nothing firing, are ignored (200).
- One investigation per `groupKey` per hour: notifications for that group within the hour return the existing
  run id (200). A group still firing at Alertmanager's next `repeat_interval` (4h by default) starts a new one.
- The token is checked before the body is read; a body that is not an alert group gets 422.
- When `ALERTMANAGER_MAX_CONCURRENT` investigations are running, new groups get 503 with `Retry-After`, and
  Alertmanager retries them (it retries 5xx responses, not 4xx).
- A started investigation answers 202 with its `run_id`; it appears in the console like any other run.

Alert text is untrusted input: it becomes the incident description the agents read.

## Local test stack

[`deploy/compose.stack.yaml`](../deploy/compose.stack.yaml) runs Prometheus, Loki, Tempo and Grafana, a
one-shot job that creates a Viewer service account token, mcp-grafana (read-only, streamable HTTP on
127.0.0.1:8000) and kubernetes-mcp-server (read-only, 127.0.0.1:8080). Every image is pinned to an exact
release; all ports bind to 127.0.0.1; the passwords in it are for local use only.

```bash
docker compose -f deploy/compose.stack.yaml up -d
```

Then, for the investigator:

```bash
DATA_PLANE=live
GRAFANA_MCP_URL=http://127.0.0.1:8000/mcp
GRAFANA_MCP_TOKEN=local-dev-mcp-token        # or your MCP_GRAFANA_SERVER_TOKEN
```

The stack's Prometheus scrapes the stack itself (each target has a `service` label), so there is real data to
query. kubernetes-mcp-server needs a cluster: set `INVESTIGATOR_KUBECONFIG` to a kubeconfig made with
`deploy/kubernetes/rbac.yaml` before starting the stack (with the default example kubeconfig it starts, lists
its tools and fails every call), and `KUBECONFIG` to the same file for the investigator's permission check.

## What is verified, and how

- **Offline, every test run:** in-process fakes of mcp-grafana and kubernetes-mcp-server
  (`simulation/mcp_fake.py`) built with the official `mcp` SDK serve the simulated worlds. Parity tests check
  that the MCP connectors give the same evidence as the native ones; contract tests check the connectors only
  call tools that exist in the recorded tool lists of mcp-grafana 2.6.0 and kubernetes-mcp-server v0.2.0
  (`tests/fixtures/mcp/`) and parse responses recorded from the real servers. Full investigations run on the MCP
  path, simulated and live, with a scripted model.
- **Against the real servers:** on the compose stack above, every metrics, logs and traces tool (including both
  scans) through mcp-grafana 2.6.0 on real Prometheus, Loki and Tempo (Prometheus scraping the stack, plus a few
  log lines and an OTLP trace pushed by hand), and the Grafana permission check against a real Viewer
  (kept) and the permission list of an Admin token (which holds write actions, so it is refused). Tempo needs
  a few seconds after ingest before a trace is searchable.
  A settled metric query re-run 35 seconds later against the live Prometheus returned the same evidence id;
  the same query with its window still reaching the present did not.
- **Not yet against a real cluster:** the Kubernetes connector and its permission check are verified only with
  the fake and the recorded tool list.
