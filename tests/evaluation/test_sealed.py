from incident_investigator.config import Settings
from incident_investigator.evaluation.runner import ordered, unsealed


def sealed_settings(**kw) -> Settings:
    base = dict(_env_file=None, llm_mode="record", llm_cache_per_run=True, firecrawl_api_key=None,
                slack_bot_token=None, slack_channel_id=None, kb_dir=None)
    return Settings(**(base | kw))


def test_sealed_settings_pass():
    assert unsealed(sealed_settings()) == []


def test_each_leak_is_refused():
    assert any("web search" in p for p in unsealed(sealed_settings(firecrawl_api_key="k")))
    assert any("Slack" in p for p in unsealed(sealed_settings(slack_bot_token="t")))
    assert any("Slack" in p for p in unsealed(sealed_settings(slack_channel_id="C1")))
    assert any("KB_DIR" in p for p in unsealed(sealed_settings(kb_dir="kb")))
    assert any("record" in p for p in unsealed(sealed_settings(llm_mode="live")))
    assert any("CACHE_PER_RUN" in p for p in unsealed(sealed_settings(llm_cache_per_run=False)))


def test_one_repeat_per_batch_keeps_its_own_shuffle():
    """A repeat run on its own (--first-repeat r --repeats 1) is ordered exactly as inside a full batch."""
    jobs = [(sc, sy, r) for r in (1, 2, 3) for sc in "abcd" for sy in ("x", "y")]
    full = ordered(jobs, "seed")
    alone = ordered([j for j in jobs if j[2] == 2], "seed")
    assert alone == [j for j in full if j[2] == 2]


def test_mcp_simulation_is_refused():
    assert any("SIMULATED_VIA_MCP" in p for p in unsealed(sealed_settings(simulated_via_mcp=True)))


def test_a_per_agent_time_limit_below_the_run_cap_is_refused():
    from incident_investigator.domain.budget import BudgetCaps

    caps = BudgetCaps(wall_seconds=3000)
    assert any("AGENT_MAX_SECONDS" in p for p in unsealed(sealed_settings(), caps))
    assert unsealed(sealed_settings(agent_max_seconds=3000), caps) == []
