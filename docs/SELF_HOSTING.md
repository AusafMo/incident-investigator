# Self-hosting

Run the investigator console on your own machine or server. Without an LLM key it is replay-only: it serves
the recorded investigations, results and docs that ship in the repository. With a key and a model it can
start live investigations against any OpenAI-compatible chat-completions endpoint.

Before exposing it or connecting production data sources, read [SECURITY.md](SECURITY.md): what it can touch,
what it stores, and where your data goes.

## Quick start (Docker Compose)

Needs Docker with the Compose plugin (v2.24 or later).

```bash
cp .env.example .env          # then edit it: LLM_* for live runs, CONSOLE_AUTH_* before exposing it
docker compose up -d --build
docker compose ps             # STATUS shows "healthy" once /api/status answers
```

Open http://127.0.0.1:8765. The compose file publishes the port on 127.0.0.1 only; see
[Exposing it on a network](#exposing-it-on-a-network) before changing that.

- Logs: `docker compose logs -f investigator`
- Stop: `docker compose down` (add `-v` to also delete the `runs` volume and every saved investigation)

Without `.env` the container still starts, in replay-only mode.

The image installs the core package with the `server` extra (agent traces, the live Kubernetes credential check) and
the `experiments` extra (so the console can start the multi-agent, hybrid and fork systems as well as the default).

An optional observability stack for testing is provided separately under `deploy/`; it is not needed to run
the console.

## Without Docker

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
uv run investigator up                                # first run: writes .env, then opens the console
uv run investigator console --port 8765 --no-browser  # later runs, or on a server
```

Both bind to 127.0.0.1 unless you pass `--host` (for example `--host 0.0.0.0`). Read the next section first.

## Access control

The console has no access control unless you configure it. Anyone who can reach the port can read every run
and, if a key is set, start investigations that spend your LLM budget. On 127.0.0.1 that is fine. Anywhere
else, set one of:

| Variable | Effect |
|---|---|
| `CONSOLE_AUTH_TOKEN` | Accepted as `Authorization: Bearer <token>` (scripts, API clients), or typed as the password at the browser's sign-in prompt with any username. |
| `CONSOLE_AUTH_USERNAME` and `CONSOLE_AUTH_PASSWORD` | HTTP basic auth for the browser prompt. Both must be set. |

You can set both; either credential is accepted. Generate a token with
`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.

When auth is on, every page, static file and API route (event streams included) needs credentials.
`/api/status` stays open so container health checks work; it reports only whether live runs are available and
the configured model id.

Basic auth and bearer tokens are sent in clear text over plain HTTP. Put the console behind a reverse proxy
that terminates TLS (Caddy, nginx, Traefik or your platform's load balancer) whenever it leaves localhost.

### Exposing it on a network

1. Set `CONSOLE_AUTH_TOKEN` (or username and password) in `.env`.
2. Either keep the loopback port and point a TLS reverse proxy on the same host at `127.0.0.1:8765`
   (recommended), or change the port mapping in `compose.yaml` to `"8765:8765"`.
3. `docker compose up -d` and check that `curl -i http://<host>:8765/api/runs` returns `401`.

The console prints a warning at startup when it listens beyond loopback with no auth configured. Inside the
container it always listens on 0.0.0.0 (that is how the published port reaches it), so the warning appears
there whenever auth is unset, even if the host only publishes on 127.0.0.1.

## Configuration

All settings are environment variables, read from `.env` in the working directory (Compose passes the same file
to the container). Empty values count as unset.

| Variable | Default | Meaning |
|---|---|---|
| `LLM_BASE_URL` | `https://api.openai.com/v1` | Any OpenAI-compatible chat-completions endpoint. |
| `LLM_API_KEY` | unset | Required for live runs. Local servers that ignore it still need a non-empty value. |
| `LLM_MODEL` | unset | Model id at that endpoint. Required for live runs. It must support tool (function) calling. |
| `LLM_MODE` | `live` | `live` calls the model; `record` calls it and stores every response; `replay` serves stored responses only, with no key. |
| `LLM_CACHE_DIR` | `runs/llm-cache` | Where `record` writes and `replay` reads responses. |
| `LLM_THINKING` | unset | Provider-specific `thinking` request field: `enabled`, `disabled` or `auto`. Not part of the OpenAI API: leave unset unless your provider accepts it. The console's *Fast* option only takes effect when this is set. |
| `LLM_REASONING_EFFORT` | unset | Sent as `reasoning_effort`: `none`, `low`, `high` or `max`, if your provider supports it. |
| `FIRECRAWL_API_KEY` | unset | Enables web search through the Firecrawl MCP server. Unset: reports say web search was unavailable. |
| `WEB_SEARCHES_PER_RUN` | `2` | Web-search cap per investigation. |
| `SLACK_BOT_TOKEN`, `SLACK_CHANNEL_ID` | unset | Post reports to a real Slack channel. Unset: messages go to a local synthetic Slack saved under `runs/`. |
| `CONSOLE_AUTH_TOKEN` | unset | See [Access control](#access-control). |
| `CONSOLE_AUTH_USERNAME`, `CONSOLE_AUTH_PASSWORD` | unset | See [Access control](#access-control). |
| `RUNS_DIR` | `runs` | Investigations, reports and traces. In the container this is the `runs` volume at `/app/runs`. |
| `KB_DIR` | unset | A persistent knowledge-base directory. Unset: each run gets a read-only one seeded from its scenario. |
| `FIX_PRS` | `dry-run` | After a critic-approved cause that lives in a repository, write the planned fix to `fix.json`, `fix.patch` and the report. Nothing is sent to GitHub ([FIX_PROTOCOL.md](FIX_PROTOCOL.md)). `off` skips it. |

### Example endpoints

```bash
# OpenAI
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-...
LLM_MODEL=gpt-6.2-sol

# Ollama on the same machine (from inside the container, the host is host.docker.internal;
# compose.yaml maps that name on Linux too)
LLM_BASE_URL=http://host.docker.internal:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=llama3.1
```

Any other OpenAI-compatible server (vLLM, a gateway, a hosted provider) works the same way: its base URL, a key
and a model id. Smaller local models may struggle with the multi-agent protocol's tool calls.

Feedback on answers, shadow mode (`REPORT_MODE`, `SLACK_SHADOW_CHANNEL_ID`) and the daily review: see [FEEDBACK.md](FEEDBACK.md).

## Replay and live

- **Replay-only** (no key or no model): the *Investigate* tab replays the recorded runs in `data/demo-runs/` and
  any finished runs in `runs/`. Starting a new investigation is disabled and `/api/status` says why.
- **Live** (key and model set, `LLM_MODE` not `replay`): *Investigate* starts new runs on the bundled scenarios.
  Each run's events, report and checkpoints are written to `runs/<run-id>/` and can be replayed later.
- **Record and replay LLM responses**: `LLM_MODE=record` stores every model response under `LLM_CACHE_DIR`;
  `LLM_MODE=replay` serves them back with no key. Replay keys include the model id and any request options
  (`LLM_THINKING`, `LLM_REASONING_EFFORT`), so replay with the same values you recorded with.

## Data and backups

Everything the console writes lives in `runs/` (the `runs` volume under Compose). Back it up with:

```bash
docker run --rm -v <project>_runs:/runs -v "$PWD":/backup busybox tar czf /backup/runs.tgz -C /runs .
```

The volume is named `<project>_runs`, where the project is the folder name by default; `docker volume ls` shows it.
The scenarios, recorded demo runs and evaluation results are baked into the image.

## Health check

`GET /api/status` returns `200` with `{"live": ..., "model": ..., "thinking": ..., "reason": ...}`. The image's
`HEALTHCHECK` polls it every 30 seconds. It stays reachable without credentials when auth is on.

## Upgrading

```bash
git pull
docker compose up -d --build
```

The `runs` volume is kept across rebuilds. Without Docker, `git pull` and the next `uv run` picks up new
dependencies from the lockfile.

### Changes to check when upgrading from earlier versions

- **No vendor defaults for the LLM.** `LLM_BASE_URL` now defaults to `https://api.openai.com/v1` and
  `LLM_MODEL` has no default. If your `.env` relied on the old defaults, set both explicitly; until `LLM_MODEL`
  is set the console stays replay-only.
- **`LLM_THINKING` is no longer `enabled` by default.** Nothing provider-specific is sent unless you set it.
  Set `LLM_THINKING=enabled` to keep the previous behaviour on a provider that supports it (the recorded
  evaluation batches ran that way), and to replay LLM caches recorded with it.
- **New:** `--host` for `console` and `up`, and the optional `CONSOLE_AUTH_*` settings.
- **Core and experiments.** The multi-agent, hybrid and fork systems moved to `incident_investigator.experiments`
  and need the `experiments` extra; tracing needs `otel` (or `server`). `uv run` from a checkout installs every extra
  (the development group includes them), and so does the Docker image. A pip install of the core alone runs the
  default system, single-verified. Code that called `application.service.investigate()` without `system=` now gets
  single-verified (it was multi-agent); the CLI, workers and console already defaulted to single-verified, and the
  Alertmanager webhook still runs multi-agent.
