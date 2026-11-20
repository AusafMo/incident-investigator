"""Runtime settings, read from the environment and `.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

LlmMode = Literal["live", "record", "replay"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True)

    # Any OpenAI-compatible chat-completions endpoint.
    llm_base_url: str = "https://ark.ap-southeast.bytepluses.com/api/v3"
    llm_api_key: SecretStr | None = None
    llm_model: str = "deepseek-v4-1-flash-261017"
    # live: call the model. record: call and store. replay: store only, a miss is an error.
    llm_mode: LlmMode = "live"
    llm_cache_dir: Path = Path("runs/llm-cache")
    # Provider reasoning switch, sent as ModelArk's `thinking` field. "disabled" is the fastest
    # (no reasoning tokens, about half the latency); unset uses the provider default.
    llm_thinking: Literal["enabled", "disabled", "auto"] | None = "enabled"
    # Reasoning depth when thinking is on, sent as `reasoning_effort` ("none" turns reasoning off). Unset uses
    # the provider default, which is "high" for DeepSeek V4.1 Flash; every recorded batch so far ran that way.
    llm_reasoning_effort: Literal["none", "low", "high", "max"] | None = None

    # Web search through the official Firecrawl MCP server. Empty key disables it.
    firecrawl_api_key: SecretStr | None = None
    firecrawl_mcp_url: str = "https://mcp.firecrawl.dev/{api_key}/v2/mcp"
    web_searches_per_run: int = 2

    # Real Slack delivery. Empty token keeps reports on the local synthetic Slack.
    slack_bot_token: SecretStr | None = None
    slack_channel_id: str | None = None

    runs_dir: Path = Path("runs")
    # Persistent knowledge base (JSON stub of a document store). Unset: each run gets a read-only knowledge
    # base seeded from its scenario's system context. Evaluation always uses the read-only mode.
    kb_dir: Path | None = None

    @property
    def web_search_enabled(self) -> bool:
        return bool(self.firecrawl_api_key and self.firecrawl_api_key.get_secret_value())


@lru_cache
def get_settings() -> Settings:
    return Settings()
