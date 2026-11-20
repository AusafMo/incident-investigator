# Incident Investigator

A multi-agent system that investigates production incidents: it plans an investigation, queries logs,
metrics, traces, deployments, config and flag changes, tickets and past incidents, works through
contradictory and missing data, and writes an evidence-backed report with ranked hypotheses, computed
confidence, facts kept apart from assumptions, and an honest "inconclusive" when the evidence is not there.

- **Three systems to compare**: this multi-agent system, a single-agent baseline and a `hybrid` (one
  investigator with scoped workers and an independent verifier). See [EVAL_RESULTS.md](docs/EVAL_RESULTS.md).
- **Seven agents**, each a real [A2A](https://a2a-protocol.org) 1.0 server: orchestrator, observability,
  change & dependency, reconciler, reasoning, verifier, reporter. Built on Microsoft Agent Framework (MAF).
- **Every claim goes through a tool call.** A fact must cite evidence ids that a tool returned in this run;
  anything else is refused and the agent retries within a cap.
- **Confidence is computed, not guessed**: the model labels evidence, a fixed function turns labels into
  probabilities, and "none of the above" keeps probability when the evidence is weak.
- **A live console** to start runs, watch them, and replay any past run step by step.
- **A blind evaluation** on 14 scored scenarios against a single-agent baseline that has the same tools.

architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · results: [`docs/EVAL_RESULTS.md`](docs/EVAL_RESULTS.md) ·

## Setup

Requirements: Python 3.13 and [uv](https://docs.astral.sh/uv/). An LLM key is needed only for live runs.

```bash
uv sync
cp .env.example .env        # then set LLM_API_KEY (any OpenAI-compatible endpoint works)
uv run pytest               # 60+ tests, offline, no key needed
```

## Use

```bash
uv run investigator investigate dev-01             # one investigation; report under runs/<id>/
uv run investigator investigate dev-01 --system single-agent
uv run investigator investigate dev-01 --system hybrid  # one investigator + workers + verifier
uv run investigator console                        # opens the console at http://127.0.0.1:8765
uv run investigator eval --batch mine --repeats 1  # scored scenarios, both systems, graded

# many investigations across worker processes (resume on another worker if one dies)
uv run investigator enqueue dev-01 dev-02 dev-03
uv run investigator worker &  uv run investigator worker &  wait
```

Each run writes `runs/<run_id>/`: `events.jsonl` (everything that happened), `report.json` / `report.md`,
`state.json` (final shared state), `slack.json` (messages posted) and `faults.json` (injected tool failures).
Agent and tool spans (OpenTelemetry GenAI conventions) go to `runs/traces.jsonl`.

### Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `LLM_BASE_URL` | BytePlus ModelArk | Any OpenAI-compatible chat-completions endpoint |
| `LLM_API_KEY` | — | Required for live runs |
| `LLM_MODEL` | `deepseek-v4-1-flash-261017` | Model id at that endpoint |
| `LLM_MODE` | `live` | `record` stores every response; `replay` serves them back with no key |
| `LLM_THINKING` | `enabled` | `disabled` is about 2x faster; `enabled` reasons before each answer |
| `LLM_REASONING_EFFORT` | provider default (`high`) | `none`, `low`, `high` or `max`; sent only when set |
| `FIRECRAWL_API_KEY` | — | Optional: gated web search for unfamiliar errors (2 searches per run) |
| `SLACK_BOT_TOKEN`, `SLACK_CHANNEL_ID` | — | Optional: post to real Slack; otherwise a local synthetic Slack |
| `KB_DIR` | — | Optional: a persistent knowledge base (JSON stub of a document store); runs write results and lessons back. Unset: a read-only copy per run |

## The investigation site

```bash
uv run investigator console          # http://127.0.0.1:8765 (use --port if it is taken)
```

- **Console view (`/`).** Pick an incident (synthetic, or real ITBench-Lite telemetry), pick an architecture
  (multi-agent, single agent, single agent with the verifier, hybrid) and press *Investigate*. You can watch:
  - which agents are working, and the data sources they query (Prometheus, Loki, OpenTelemetry, GitHub, Kubernetes,
    flags, the knowledge base, web search, Slack), with each query's result
  - the messages agents send each other, labelled by intent
  - the theories, with probabilities that move as evidence is labelled against the 0.60 gate
  - the verifier's verdicts, the evidence ledger (facts, assumptions, refused writes), the budget used, and the final
    report with its causal chain, actions and the post to the on-call channel
  *Fast* turns model thinking off for a quicker live demo. *Replay a past run* plays any finished run's event log
  at 4-200x.
- **Drawing view (`/drawing`).** The same live run as a construction drawing. Every query leaves a line (solid:
  data, dashed: none, dotted: failed), and every theory is a dimension measured against the gate.
- Both views read the same event stream the system writes to `runs/<id>/events.jsonl`; nothing on screen is invented.
  The held-out evaluation worlds are never offered.

## Held-out evaluation worlds

The final evaluation follows a pre-registered protocol ([docs/EVAL_PROTOCOL.md](docs/EVAL_PROTOCOL.md)). Its headline
set is 30 held-out worlds that no system has seen. They are generated at the freeze, with the release tag's commit
SHA as the seed, so nobody picks the instances:

```bash
uv run python scripts/scenarios/heldout.py --seed <tag-sha>   # data/scenarios/hx-01..30 + answer sheets
uv run python scripts/scenarios/validate.py                   # scale, realism, matrix and evidence reachability
uv run python scripts/scenarios/scale.py                      # sx-*: the 14 scored scenarios inside a large system
uv run python scripts/analyze_final.py docs/eval/<batch>       # pre-registered statistics and decisions
```

Each held-out world has 40-60 services, 20k+ log lines, about 600 per-pod metric series, symptom propagation
through callers, noise, unrelated "movers", near-miss decoys, flaky tools and, in a fifth of them, a source
returning no data. Generated worlds are not committed; the same seed regenerates them byte for byte.

## Repository layout

```
src/incident_investigator/
  domain/          pure logic: incident, evidence, ledger + gate, hypotheses, confidence, task graph, events, report
  application/     agents (roster, prompts, A2A hosting, intent extension), tools, middleware, orchestrator, baseline
  infrastructure/  connectors (Prometheus, Loki, GitHub, Slack, Firecrawl MCP, fixture-backed sources), LLM client,
                   record/replay, DeepSeek tool-call repair, telemetry, run store
  simulation/      scenario worlds and vendor-shaped synthetic upstreams with fault injection
  evaluation/      grader and batch runner
  interface/       CLI and the console (FastAPI + server-sent events)
data/scenarios/    3 development + 14 scored scenario worlds (no answers inside)
data/ground_truth/ answer sheets, read only by the grader
scripts/scenarios/ the scripts that generate the worlds and answer sheets
tests/             mirrors the source layout
```

## Limitations

- **Data is simulated.** Connectors speak the real Prometheus, Loki, GitHub and Slack APIs, but against
  synthetic upstreams that support only the query subset the connectors generate. Traces, feature flags,
  tickets, past incidents and system context are fixture-backed behind the same interface.
- **System context is a snapshot assumed to be current.** Keeping it fresh (knowledge sync) is designed, not built.
- **Tuned on three development scenarios with thinking disabled.** Prompts and confidence weights were fixed
  before the scored runs.
- **One model for everything.** The deterministic grader avoids an LLM judge sharing the model's blind spots.
- **DeepSeek tool calls sometimes leak as text** on ModelArk. A middleware repairs complete calls;
  truncated ones are lost and recovered by a nudge.
- **LangWatch export is a stub.** Traces go to a local JSONL file.
- **Single-host scaling only.** Workers, leases, checkpoints and the knowledge base use file-backed stubs with
  file locks. The multi-host backends (Redis/SQS/Postgres queue, object storage, MongoDB) are designed in
  `docs/ARCHITECTURE.md`, not built.

## External dependencies

| Dependency | Used for | Needed for |
|---|---|---|
| An OpenAI-compatible LLM endpoint (default: DeepSeek V4.1 Flash on BytePlus ModelArk) | all agents | live runs (not tests, not replay) |
| Firecrawl MCP server (`mcp.firecrawl.dev`) | gated web search | optional |
| Slack Web API | report delivery | optional |

Python libraries are pinned in `pyproject.toml`: `agent-framework-core`, `-openai` and `-a2a` (MAF slim install),
`a2a-sdk`, `mcp`, `fastapi`, `uvicorn`, `httpx`, `pydantic`, `pydantic-settings`, `slack-sdk`,
`opentelemetry-sdk`, `tenacity` (retries), `purgatory` (circuit breakers).

## Built with an AI coding assistant

