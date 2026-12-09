# Incident Investigator

AI agents that investigate production incidents: they query metrics, logs, traces, deploys, config, flags and
Kubernetes, work through misleading and missing data, and write an evidence-backed report. The report has ranked
causes with computed confidence, facts kept apart from assumptions, recommended actions, and an honest "can't tell
yet" when the evidence is not there.

The site has tabs for:
- **Investigate:** start a live investigation or replay a recorded one
- **Architecture:** diagrams, with the design decisions folded in
- **Dataset and tests:** the incident sets and the test inventory
- **Results:** the comparison with a single agent, in plain words (full evaluation, protocol and review folded in)

## Run it in two steps

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) (one line; it brings Python 3.13).
2. From the repo folder:

```bash
uv run investigator up
```

That installs everything, asks once for an LLM key (press Enter to skip), and opens the site:

- **Without a key** you can replay real recorded investigations, including all four setups on a held-out
  incident and on real ITBench-Lite telemetry, and read "How we tested".
- **With a key** (any OpenAI-compatible endpoint; the defaults target DeepSeek V4.1 Flash), *Investigate* starts
  a live run. The page says **Live** and counts the model calls as they happen.

Other one-liners:

```bash
uv run pytest -q                                   # the test suite: offline, no key needed
uv run investigator investigate sc-04              # one investigation in the terminal
uv run python scripts/scenarios/heldout.py --seed ab3f229fc9ae3d4142b59da53f34f8ac7e6adaf6 && \
  uv run python scripts/scenarios/validate.py      # regenerate and validate the 30 held-out worlds
                                                   # (the seed is the frozen code's commit, tag eval-final-code)
```

What's inside:

- **Four setups compared** on the same tools and budgets: a seven-agent team (orchestrator, observability,
  change, reconciler, reasoning, verifier, reporter; each agent a real [A2A](https://a2a-protocol.org) 1.0 server
  on Microsoft Agent Framework), a single agent, a single agent with a verifier, and a hybrid.
- **Every claim goes through a tool call.** A fact must cite evidence ids a tool returned in this run.
- **Confidence is computed, not guessed.** The model labels evidence; a fixed function turns labels into
  probabilities, with a "none of the above" share.
- **A pre-registered evaluation** on 30 held-out incidents, designed and reviewed by a second AI model (see [About the review](docs/EVAL_RESULTS.md))
  ([EVAL_RESULTS.md](docs/EVAL_RESULTS.md)).

## Install as a package

```bash
pip install incident-investigator            # core: one investigator + critic, connectors, console, SDK
export LLM_API_KEY=... LLM_MODEL=...         # any OpenAI-compatible endpoint (LLM_BASE_URL); LLM_MODEL has no default
investigator investigate dev-01              # a bundled demo world (dev-01..03): no infrastructure needed
investigator investigate --live --alert alert.json   # your own sources, configured in .env (docs/CONNECTORS.md)
```

Extras: `[server]` (tracing, the live Kubernetes credential check), `[experiments]` (multi-agent team, team-fork,
hybrid, fork). The recorded demo runs, the scored scenarios and `investigator eval` need a clone of this repository
or the Docker image; the package carries only the demo worlds. Python API: [docs/SDK.md](docs/SDK.md).

## Self-hosting

`docker compose up -d` runs the console from the included `Dockerfile` and `compose.yaml`. Docker setup, optional
access control (required before exposing it beyond localhost) and every setting:
[docs/SELF_HOSTING.md](docs/SELF_HOSTING.md).

## Use

```bash
uv run investigator investigate dev-01             # one investigation; report under runs/<id>/
uv run investigator investigate dev-01 --system single-agent
uv run investigator investigate dev-01 --system hybrid  # experiment ([experiments] extra; in the dev install)
uv run investigator investigate --live --alert alert.json  # an alert against the live sources in .env
uv run investigator console                        # opens the console at http://127.0.0.1:8765
uv run investigator eval --batch mine --repeats 1  # scored scenarios, single-verified and single-agent, graded

# from Python: docs/SDK.md (pip install incident-investigator; [server] and [experiments] are extras)

# many investigations across worker processes (resume on another worker if one dies)
uv run investigator enqueue dev-01 dev-02 dev-03
uv run investigator worker &  uv run investigator worker &  wait
```

Each run writes `runs/<run_id>/`: `events.jsonl` (everything that happened), `report.json` / `report.md`,
`state.json` (final shared state), `slack.json` (messages posted), `faults.json` (injected tool failures) and
`fix.json` / `fix.patch` (the fix-PR dry run).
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
| `FIX_PRS` | `dry-run` | Fix PRs (D-56): after a critic-approved cause in a repository change, write the planned fix and its patch to `runs/<id>/fix.json`, `fix.patch` and the report. Nothing is sent to GitHub; opening draft PRs is not supported yet ([docs/FIX_PROTOCOL.md](docs/FIX_PROTOCOL.md)). `off` skips it |

## The investigation site

```bash
uv run investigator console          # http://127.0.0.1:8765 (use --port if it is taken)
```

- Pick an incident (synthetic, or real ITBench-Lite telemetry), pick an architecture
  (multi-agent, single agent, single agent with the verifier, hybrid) and press *Investigate*. You can watch:
  - which agents are working, and the data sources they query (Prometheus, Loki, OpenTelemetry, GitHub, Kubernetes,
    flags, the knowledge base, web search, Slack), with each query's result
  - the messages agents send each other, labelled by intent
  - the theories, with probabilities that move as evidence is labelled against the 0.60 gate
  - the verifier's verdicts, the evidence ledger (facts, assumptions, refused writes), the budget used, and the final
    report with its causal chain, actions and the post to the on-call channel
  *Fast* turns model thinking off for a quicker live demo. *Replay a past run* plays any finished run's event log
  at 4-200x. The *What's happening* tab narrates every step in plain words.
- The site reads the same event stream the system writes to `runs/<id>/events.jsonl`; nothing on screen is invented.
  The held-out evaluation worlds are never offered.

## Held-out evaluation worlds

The final evaluation follows a pre-registered protocol ([docs/EVAL_PROTOCOL.md](docs/EVAL_PROTOCOL.md)). Its headline
set is 30 held-out worlds that no system has seen. They are generated at the freeze, with the release tag's commit
SHA as the seed, so nobody picks the instances:

```bash
uv run python scripts/scenarios/heldout.py --seed ab3f229fc9ae3d4142b59da53f34f8ac7e6adaf6   # hx-01..30 + answer sheets
uv run python scripts/scenarios/validate.py                   # scale, realism, matrix and evidence reachability
uv run python scripts/scenarios/scale.py                      # sx-*: the 14 scored scenarios inside a large system
uv run python scripts/analyze_final.py docs/eval/<batch>       # pre-registered statistics and decisions
```

Each held-out world has 40-60 services, 20k+ log lines, about 600 per-pod metric series, symptom propagation
through callers, noise, unrelated "movers", near-miss decoys, flaky tools and, in a fifth of them, a source
returning no data. The generated worlds are not committed; the same seed regenerates them byte for byte, and
`data/ground_truth/MANIFEST.sha256` checks the answer sheets.

**Commit ids in the evaluation docs.** The history was cleaned of unrelated files after the evaluation, which
rewrote every commit. Ids quoted in `docs/EVAL_*.md`, `docs/FINAL_REVIEW.md` and the recorded runs' `meta.json` (for
example the seed `ab3f229…`) are from the original history and do not exist here. The tags `eval-pilot`,
`eval-final-code` and `eval-final` sit on the rewritten counterparts of those commits. What you can still check: the
seed string regenerates the 30 worlds byte for byte, and the answer sheets match the manifest. What you can no longer
check from this repository: that the seed commit was made before the run.

## Repository layout

```
src/incident_investigator/
  domain/          pure logic: incident, evidence, ledger + gate, hypotheses, confidence, task graph, events, report
  application/     the investigator (baseline), the verifier (verification, recheck), agent runtime, roles, prompts,
                   intent messages, tools, middleware, report building
  experiments/     experimental systems (the [experiments] extra): multi-agent team over A2A, team-fork, hybrid, fork
  sdk.py           the public Python API (docs/SDK.md)
  infrastructure/  connectors (Prometheus, Loki, GitHub, Slack, Firecrawl MCP, fixture-backed sources), LLM client,
                   record/replay, DeepSeek tool-call repair, telemetry, run store
  simulation/      scenario worlds and vendor-shaped synthetic upstreams with fault injection
  evaluation/      grader and batch runner
  interface/       CLI and the console (FastAPI + server-sent events)
data/scenarios/    3 development, 14 scored, 30 held-out (hx) and 14 scale (sx) worlds (no answers inside)
data/ground_truth/ answer sheets, read only by the grader
scripts/scenarios/ the scripts that generate the worlds and answer sheets
tests/             mirrors the source layout
```

## Limitations

- **Data is simulated.** Connectors speak the real Prometheus, Loki, GitHub and Slack APIs, but against
  synthetic upstreams that support only the query subset the connectors generate. Traces, feature flags,
  tickets, past incidents and system context are fixture-backed behind the same interface.
- **System context is a snapshot assumed to be current.** Keeping it fresh (knowledge sync) is designed, not built.
- **The quoted result is a sample run.** It has 2 repeats on 30 held-out worlds and can detect only effects of
  about 25 points. A 5-repeat run is committed to (`docs/EVAL_PROTOCOL.md`, A7).
- **Some tuning used scored scenarios.** Round-2 fixes came partly from the 14 scored scenarios (disclosed in
  `docs/DECISIONS.md`). The quoted result uses held-out worlds generated after the code froze.
- **The held-out worlds have no deliberately contradicting observations.** They do have misleading evidence and
  tool failures. Contradictions are covered by the 14-scenario set (sc-10, sc-11, sc-12).
- **On ITBench-Lite, the frozen impact-time rule** dates the impact before the injected fault in about half of the
  new scenarios (A6). This hurts every setup equally.
- **One model for everything.** The deterministic grader avoids an LLM judge sharing the model's blind spots.
- **DeepSeek tool calls sometimes leak as text** on ModelArk. A middleware repairs complete calls;
  truncated ones are lost and recovered by a nudge.
- **LangWatch export is a stub.** Traces go to a local JSONL file.
- **Single-host scaling only.** Workers, leases, checkpoints and the knowledge base use file-backed stubs with
  file locks. The multi-host backends (Redis/SQS/Postgres queue, object storage, MongoDB) are designed in
  `docs/ARCHITECTURE.md`, not built.

## License

Apache-2.0, see [LICENSE](LICENSE). The ITBench-Lite snapshots under `data/itbench/` are derived from
[ITBench-Lite](https://huggingface.co/datasets/ibm-research/ITBench-Lite) (Apache-2.0; Jha et al., 2025,
[arXiv:2502.05352](https://arxiv.org/abs/2502.05352)).

## External dependencies

| Dependency | Used for | Needed for |
|---|---|---|
| An OpenAI-compatible LLM endpoint (default: DeepSeek V4.1 Flash on BytePlus ModelArk) | all agents | live runs (not tests, not replay) |
| Firecrawl MCP server (`mcp.firecrawl.dev`) | gated web search | optional |
| Slack Web API | report delivery | optional |
| Google Fonts | site typography | optional (falls back to system fonts) |
| jsDelivr (mermaid) | the folded architecture diagrams in the site | optional |
| Hugging Face (ITBench-Lite dataset) | `investigator itbench select/import` | only to re-import real telemetry |

Python libraries are pinned in `pyproject.toml`: `agent-framework-core`, `-openai` and `-a2a` (MAF slim install),
`a2a-sdk`, `mcp`, `fastapi`, `uvicorn`, `httpx`, `pydantic`, `pydantic-settings`, `slack-sdk`,
`opentelemetry-sdk`, `tenacity` (retries), `purgatory` (circuit breakers), `pyyaml` (ITBench answer files).
