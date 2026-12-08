"""LLM settings are provider-neutral: no vendor endpoint, model or request fields by default."""

import pytest

from incident_investigator.config import Settings
from incident_investigator.infrastructure.llm.client import LlmConfigError, build_chat_client, request_options


def test_live_runs_need_a_model(tmp_path):
    keyed = Settings(_env_file=None, llm_api_key="test-key", llm_cache_dir=tmp_path)
    assert not keyed.live_ready  # no model: replay-only
    with pytest.raises(LlmConfigError, match="LLM_MODEL"):
        build_chat_client(keyed)
    assert keyed.model_copy(update={"llm_model": "some-model"}).live_ready
    # Replay needs neither a key nor a model.
    build_chat_client(Settings(_env_file=None, llm_mode="replay", llm_cache_dir=tmp_path))
    assert request_options(Settings(_env_file=None)) == {}  # nothing provider-specific is sent by default
