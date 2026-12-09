"""Runtime settings, read from the environment and `.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

LlmMode = Literal["live", "record", "replay"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True)

    # Any OpenAI-compatible chat-completions endpoint (OpenAI, a local Ollama or vLLM server, a gateway).
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr | None = None
    # Model id at that endpoint. Required for live and record runs; there is no default.
    llm_model: str | None = None
    # live: call the model. record: call and store. replay: store only, a miss is an error.
    llm_mode: LlmMode = "live"
    llm_cache_dir: Path = Path("runs/llm-cache")
    # One cache directory per run (llm_cache_dir/<run_id>). Repeats of a scenario, and systems that share a first
    # request, otherwise overwrite each other's recordings and only the last one replays. Evaluation batches set it.
    llm_cache_per_run: bool = False
    # Fix PRs (D-56, docs/FIX_PROTOCOL.md): "dry-run" writes the gate's plan and patch to the run folder and the report;
    # "off" skips it. Opening draft PRs is not offered until a gate passes the protocol's bar.
    fix_prs: Literal["off", "dry-run"] = "dry-run"
    # Wall-time limit for one agent invocation (its tool loop, or one delegated task). Separate from the run's wall
    # cap: a system that splits work across agents gets this limit per agent, so the evaluation raises it to the
    # run cap to leave the run cap as the only time limit for every system.
    agent_max_seconds: float = 300.0
    # Provider reasoning switch, sent as a `thinking` request field. Not part of the OpenAI API, so unset by
    # default (nothing is sent); set it only for providers that accept it. "disabled" is the fastest.
    llm_thinking: Literal["enabled", "disabled", "auto"] | None = None
    # Reasoning depth, sent as `reasoning_effort` ("none" turns reasoning off). Unset uses the provider default.
    llm_reasoning_effort: Literal["none", "low", "high", "max"] | None = None

    # Console access. Both unset: the console is open (fine on 127.0.0.1, unsafe on a public address).
    # A token is accepted as `Authorization: Bearer <token>`, or as the password of HTTP basic auth.
    console_auth_token: SecretStr | None = None
    console_auth_username: str | None = None
    console_auth_password: SecretStr | None = None

    # Web search through the official Firecrawl MCP server. Empty key disables it.
    firecrawl_api_key: SecretStr | None = None
    firecrawl_mcp_url: str = "https://mcp.firecrawl.dev/{api_key}/v2/mcp"
    web_searches_per_run: int = 2

    # Real Slack delivery. Empty token keeps reports on the local synthetic Slack.
    slack_bot_token: SecretStr | None = None
    slack_channel_id: str | None = None

    # --- Data plane (docs/CONNECTORS.md) ---------------------------------------------------------------
    # simulated: scenario worlds behind simulated upstreams. live: real systems; a source that is not
    # configured below is left out entirely (no tool, no prompt mention).
    data_plane: Literal["simulated", "live"] = "simulated"
    # Simulated runs only: serve metrics, logs, traces and Kubernetes through in-process fakes of the official
    # MCP servers, so the MCP code path runs end to end without real infrastructure.
    simulated_via_mcp: bool = False
    # Service catalogue (owners, repos, dependencies, label mappings); see services.example.yaml.
    services_file: Path | None = None
    # Seconds allowed for one MCP tool call.
    mcp_timeout: float = 30.0
    # Live sources: window bounds later than now minus this many seconds are pulled back to it, so data still
    # arriving cannot change a recorded query's answer when the critic re-runs it.
    ingest_delay_seconds: float = 60.0

    # Grafana MCP server (metrics, logs, traces). Either the URL of a running server (streamable HTTP) with its
    # caller token, or a command that starts it over stdio (read-only flags are added to the command).
    grafana_mcp_url: str | None = None
    grafana_mcp_token: SecretStr | None = None
    grafana_mcp_command: str | None = None
    # Passed to a stdio-launched server. Use a Viewer service account token: Grafana enforces read-only too.
    grafana_url: str | None = None
    grafana_service_account_token: SecretStr | None = None
    # Which of the Grafana-backed sources to use (drop "traces" without a Tempo datasource).
    grafana_sources: str = "metrics,logs,traces"
    # Datasource UIDs; unset means the first datasource of that type in Grafana.
    grafana_prometheus_uid: str | None = None
    grafana_loki_uid: str | None = None
    grafana_tempo_uid: str | None = None
    # Label names: the service label in Prometheus and Loki, the level label in Loki, the service attribute in Tempo.
    service_label: str = "service"
    log_level_label: str = "level"
    trace_service_attribute: str = "resource.service.name"
    # Lines per Loki query; match mcp-grafana's --max-loki-log-limit (default 100).
    max_log_lines: int = 100

    # Kubernetes MCP server: URL of a running server, or a command that starts it over stdio (this app writes
    # its read-only TOML config). KUBECONFIG is passed to a stdio-launched server.
    kubernetes_mcp_url: str | None = None
    kubernetes_mcp_command: str | None = None
    kubeconfig: Path | None = None
    kubernetes_namespace: str = "default"

    # GitHub deployments and compare (native REST client). Repos come from the service catalogue.
    github_token: SecretStr | None = None
    github_api_url: str = "https://api.github.com"

    # Live sources whose credential may write (or cannot be checked) are refused at startup. true keeps them,
    # with a loud warning. Agents still only call read-only tools; this is about what a leaked process could do.
    allow_write_credentials: bool = False

    # Alertmanager webhook intake (POST /api/alertmanager). Unset token: the endpoint is disabled.
    alertmanager_token: SecretStr | None = None
    alertmanager_max_concurrent: int = 2
    # A group already investigated within this many seconds is not investigated again. Longer than Alertmanager's
    # default repeat_interval (4h), so a group that keeps firing is not re-investigated on every re-send.
    alertmanager_dedupe_seconds: int = 4 * 3600 + 15 * 60

    runs_dir: Path = Path("runs")
    # Persistent knowledge base (JSON stub of a document store). Unset: each run gets a read-only knowledge
    # base seeded from its scenario's system context. Evaluation always uses the read-only mode.
    kb_dir: Path | None = None

    # Where reports are posted. on_call: SLACK_CHANNEL_ID. shadow: SLACK_SHADOW_CHANNEL_ID, a private review channel,
    # while an operator builds trust in the answers. Shadow mode never falls back to the on-call channel.
    report_mode: Literal["on_call", "shadow"] = "on_call"
    slack_shadow_channel_id: str | None = None

    @property
    def live_ready(self) -> bool:
        """Whether live investigations can start: a key and a model, and not replay-only."""
        return self.llm_mode != "replay" and self.llm_api_key is not None and bool(self.llm_model)

    @property
    def web_search_enabled(self) -> bool:
        return bool(self.firecrawl_api_key and self.firecrawl_api_key.get_secret_value())


@lru_cache
def get_settings() -> Settings:
    return Settings()
