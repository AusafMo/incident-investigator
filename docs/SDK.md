# Python SDK

The investigator is a Python package as well as a service. The same code runs behind the CLI, the console, the
workers and the SDK: each investigation is written under `runs/<run_id>/` (events, report, state), whichever way it
was started.

The package is not on PyPI yet; install it from the repository:

```bash
pip install "incident-investigator @ git+https://github.com/AusafMo/incident-investigator"
```

That is the core: the default system (`single-verified`), simulated and live sources, and the demo worlds `dev-01..03`.
Extras go in brackets after the name: `[server]` adds agent traces (OpenTelemetry) and the live Kubernetes credential
check; `[experiments]` adds the experimental systems (multi-agent over A2A, team-fork, hybrid, fork). `investigator eval`
and the recorded demo runs need a clone.

With uv, from a checkout: `uv sync` installs core plus the development group (which includes every extra);
`uv sync --no-dev --extra server` installs what the Docker image runs.

## A first investigation (simulated data plane)

A scenario world (`data/scenarios/<name>`) serves synthetic metrics, logs, traces, deployments and diffs
in-process, so this needs no infrastructure, only an OpenAI-compatible model endpoint.

<!-- sdk-example: tests/test_sdk.py runs this block offline with a scripted model -->
```python
import asyncio
import os

from incident_investigator import Investigator


async def main() -> None:
    investigator = Investigator(
        model=os.environ["LLM_MODEL"],
        api_key=os.environ["LLM_API_KEY"],
        base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
        runs_dir="runs",
    )
    run = await investigator.run_scenario("data/scenarios/sc-01")
    report = run.report
    print(f"{report.incident_id}: {report.verdict}")
    if report.root_cause:
        print(f"root cause: {report.root_cause.category} on {report.root_cause.service}")
    for h in report.hypotheses[:3]:
        print(f"  {h.id} P={h.probability:.2f} {h.statement}")
    print(f"events, report and state: {run.run_dir}")


if __name__ == "__main__":
    asyncio.run(main())
```

`investigate_scenario(...)` returns the `Report` alone; `run_scenario(...)` returns the run (report, run directory,
final state). Arguments left unset come from the environment and `.env` (`LLM_MODEL`, `LLM_API_KEY`,
`LLM_BASE_URL`, `LLM_THINKING`, ...), exactly as for the CLI.

## Investigating real systems

```python
from incident_investigator import Investigator, github, grafana_mcp, kubernetes_mcp

investigator = Investigator(
    model="...", api_key="...",
    sources=[
        grafana_mcp(url="http://grafana-mcp:8000/mcp", token="..."),   # metrics, logs, traces
        kubernetes_mcp(url="http://k8s-mcp:8080/mcp", kubeconfig="~/.kube/viewer"),
        github(token="github_pat_..."),                                # deployments and diffs
    ],
    catalog="services.yaml",   # repos, owners, dependencies, label mappings (services.example.yaml)
)
report = await investigator.investigate("alert.json")
```

`investigate` takes an `Incident`, its JSON (a dict or a file, the shape of `data/scenarios/*/incident.json`), or an
Alertmanager webhook payload. With no `sources`, the live sources configured in the environment are used
(docs/CONNECTORS.md). Every source is read-only: each credential is checked for write power before its tools are
offered, and a source that may write, or cannot be checked, is dropped (unless `ALLOW_WRITE_CREDENTIALS=true`).

The CLI does the same: `investigator investigate --live --alert alert.json`.

## Custom sources

A data-plane slot (`metrics`, `logs`, `traces`, `deploys`, `diffs`, `flags`, `tickets`, `context`, `history`, `web`,
`kubernetes`) can be backed by your own connector. Subclass `Connector`, declare the slot's category, and implement
the methods of the built-in connector for that slot (`infrastructure/connectors/`); each one wraps its fetch in
`self.run(...)`, which adds retries, a circuit breaker, a per-run cache and the conversion to a `ToolResult`.

```python
from incident_investigator import Connector, Evidence, SourceKind, ToolResult, connector_source


class TicketsFromMyTracker(Connector):
    name = "my-tracker"
    category = "work/issues"          # the tickets slot
    kind = SourceKind.TICKETS

    async def search_tickets(self, query: str, start: str, end: str) -> ToolResult:
        args = {"query": query, "start": start, "end": end}

        async def fetch() -> Evidence | None:
            tickets = await my_tracker.search(query, start, end)   # your client; read-only
            if not tickets:
                return None                                        # reported to the agent as NO_DATA
            return self.evidence(query=args, summary="\n".join(t.title for t in tickets),
                                 records=[t.as_dict() for t in tickets])

        return await self.run("search_tickets", args, fetch)


investigator = Investigator(sources=[connector_source("tickets", TicketsFromMyTracker)])
```

`connector_source(slot, factory)` calls `factory(http=None, breakers=..., attempts=3, on_event=...)` once per run,
so the class itself is a factory; pass a function to supply your own HTTP client. The startup credential checks
cover the built-in sources only: give a custom connector a read-only credential.

## Systems

`Investigator(system=...)` picks the system: `single-verified` (default: one investigator plus an independent
verifier that re-runs the leader's key queries before approving) or `single-agent` (the same investigator, no
verifier). The experiments (`multi-agent`, `hybrid`, `fork`) live in `incident_investigator.experiments` and need
the `experiments` extra.

## Testing without a model

`client_factory` builds the chat client for each agent role. Tests pass MAF chat clients that play scripted turns
(`infrastructure/llm/scripted.py`), so whole investigations run offline; `tests/test_sdk.py` runs the example above
that way.
