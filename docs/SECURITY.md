# Security model

What the investigator can touch, what it stores, where your data goes, and what you are responsible for when you
run it. Read this before pointing it at production systems.

## Boundaries

- **It reads; it does not change your systems.** Every data tool is a query: metrics, logs, traces, deploy
  history, Kubernetes objects, the knowledge base. No tool restarts, scales, rolls back or edits anything. The
  report recommends actions; a person carries them out.
- **The one write is the report.** When Slack is configured, the bot posts one message per investigation and
  updates it as the investigation progresses (`chat.postMessage`, `chat.update`). Nothing else is posted.
- **Read-only is the platform's job, not the agent's.** The code only issues reads, but treat that as a
  convenience. Give every credential read-only rights at the source (see the checklist), so a bug or a confused
  model cannot write even if it tried. In live mode each credential is checked at startup, and a source whose
  credential can write, or cannot be checked, is left out ([CONNECTORS.md](CONNECTORS.md#read-only-enforced-in-layers)).
- **Untrusted text reaches the model.** Log lines, alert annotations, commit messages and ticket bodies are written
  by people and programs you don't control, and some of it will look like instructions. Because the agents cannot
  write, the worst a hostile log line can do is mislead a report. The safeguards against that are that every fact
  must cite data a tool returned, a cause is reported only at 60% likelihood with a clear lead, and a critic must
  agree. Those lower the risk; they don't remove it. **A bad run can still post a confident, wrong report.** Treat
  reports as a well-sourced first draft, not as a decision.

## Who can use it

- The console binds to `127.0.0.1` by default. On any other address, set `CONSOLE_AUTH_TOKEN` or
  `CONSOLE_AUTH_USERNAME`/`CONSOLE_AUTH_PASSWORD` and put a TLS-terminating proxy in front
  ([SELF_HOSTING.md](SELF_HOSTING.md#access-control)). Everyone with access can start investigations (which spend
  model credits) and read every report.
- `/api/status` is open without credentials so health checks work. It reports whether live runs are possible and
  why not; it does not return keys, reports or incident data.
- `/api/alertmanager` (the alert webhook) skips console auth and checks its own `ALERTMANAGER_TOKEN` instead; it is
  off unless that is set. It can only start investigations, capped by `ALERTMANAGER_MAX_CONCURRENT`
  ([CONNECTORS.md](CONNECTORS.md#alertmanager-webhook)).

## What a deployment stores

Everything lives under `runs/` (a volume in the container):

| Path | Contents | Sensitive? |
| --- | --- | --- |
| `runs/<run>/events.jsonl` | Every tool call with its arguments, a summary of each result, evidence ids, hypotheses, scores | Yes: service names, metric values, excerpts of logs |
| `runs/<run>/report.json`, `report.md` | The final report | Yes |
| `runs/<run>/slack.json` | Messages posted (or, without Slack, the local stand-in) | Yes |
| `runs/llm-cache/` | Model responses, only in `record` mode | Yes: responses can quote log lines |

Nothing is sent anywhere by default except the calls below. Delete `runs/` to remove it all; there is no other
store.

## Where data leaves your network

| Destination | What is sent | When |
| --- | --- | --- |
| Your LLM endpoint (`LLM_BASE_URL`) | The alert, the agents' instructions and **tool results: metric values, log lines, deploy and object metadata** | Every live investigation |
| Firecrawl | Search queries the agents write (usually an error message or a library name) | Only if `FIRECRAWL_API_KEY` is set |
| Slack | The report text | Only if `SLACK_BOT_TOKEN` is set |
| Your data sources | Read queries | Every live investigation |

The model endpoint is by far the largest flow. If your logs can contain customer data or secrets, either run a
model you host yourself (any OpenAI-compatible server, for example Ollama or vLLM) or confirm the provider's data
retention terms first. Redact secrets at the logging layer; the investigator does not scrub log lines.

## Credentials

All credentials come from environment variables (`.env`, or your platform's secret store). They are never written
to `runs/` or sent to the model. Firecrawl's hosted server takes its key in the URL, so the HTTP client loggers
are held at WARNING (they log full URLs at INFO); don't lower them in production. Scope each credential down:

| Credential | Minimum it needs |
| --- | --- |
| `LLM_API_KEY` | Chat completions only. Set a spend limit at the provider. |
| `SLACK_BOT_TOKEN` | `chat:write`, and membership of the one channel it posts to. |
| `FIRECRAWL_API_KEY` | Search. Optional. |
| `ALERTMANAGER_TOKEN` | A random value shared only with Alertmanager, different from `CONSOLE_AUTH_TOKEN`. Optional. |
| Data sources | Read-only: a Grafana Viewer service account; a Kubernetes identity bound to the built-in `view` role; a read-only, fine-grained repository token ([CONNECTORS.md](CONNECTORS.md#read-only-enforced-in-layers)). |

## Deployer checklist

1. Keep the console on `127.0.0.1`, or set console auth and serve it over TLS.
2. Give every data-source credential read-only rights at the source.
3. Choose where model traffic goes: a self-hosted model for sensitive logs, or a provider whose retention terms you
   have checked.
4. Set a spend limit on the model key, and keep the per-run caps (tool calls, tokens, time) at their defaults until
   you know your costs.
5. Start in one service, posting to a private review channel, and widen only when the reports hold up.
6. Back up or prune `runs/` on a schedule; it holds incident data.

## Offboarding and shutting it off

- **Remove a person:** rotate `CONSOLE_AUTH_TOKEN` (or the password). Everyone shares the one credential, so
  rotation is the only way to revoke one person.
- **Shut it off:** stop the container or process, then revoke the model key, the Slack token and every data-source
  credential. Delete `runs/` if you don't need the history.

## Reporting a vulnerability

Please report security issues privately through the repository's security advisory page rather than a public issue.
