"""Shadow mode: reports go to a private review channel, and never fall back to on-call."""

import json

from incident_investigator.application.service import investigate
from incident_investigator.config import Settings
from incident_investigator.infrastructure.delivery import (SYNTHETIC_ON_CALL, SYNTHETIC_REVIEW, report_route,
                                                           review_route)
from tests.application.harness import offline_settings
from tests.application.test_orchestrator import factory, multi_routes
from tests.worlds import write_world


def settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def test_routes_by_mode():
    assert report_route(settings()).channel == SYNTHETIC_ON_CALL
    assert not report_route(settings()).real
    on_call = report_route(settings(slack_bot_token="xoxb-1", slack_channel_id="C-ONCALL"))
    assert on_call.real and on_call.channel == "C-ONCALL" and on_call.mode == "on_call"
    shadow = report_route(settings(slack_bot_token="xoxb-1", slack_channel_id="C-ONCALL", report_mode="shadow",
                                   slack_shadow_channel_id="C-REVIEWERS"))
    assert shadow.real and shadow.channel == "C-REVIEWERS" and shadow.mode == "shadow"
    offline = report_route(settings(report_mode="shadow"))
    assert not offline.real and offline.channel == SYNTHETIC_REVIEW


def test_shadow_without_a_review_channel_never_posts_to_on_call():
    route = report_route(settings(slack_bot_token="xoxb-1", slack_channel_id="C-ONCALL", report_mode="shadow"))
    assert not route.real and route.channel != "C-ONCALL" and "not sent to the on-call channel" in route.note


def test_review_route_prefers_the_review_channel():
    assert review_route(settings()) is None
    assert review_route(settings(slack_bot_token="xoxb-1", slack_channel_id="C-ONCALL")).channel == "C-ONCALL"
    both = review_route(settings(slack_bot_token="xoxb-1", slack_channel_id="C-ONCALL", slack_shadow_channel_id="C-R"))
    assert both.channel == "C-R" and both.shadow


async def test_shadow_run_posts_only_to_the_review_channel(tmp_path):
    s = offline_settings(tmp_path).model_copy(update={"report_mode": "shadow"})
    result = await investigate(write_world(tmp_path / "w"), s, system="multi-agent", client_factory=factory(multi_routes()),
                               connector_timeout=0.05, knowledge="ephemeral")
    messages = json.loads((result.run_dir / "slack.json").read_text())
    assert messages and {m["channel"] for m in messages} == {SYNTHETIC_REVIEW}
    assert json.loads((result.run_dir / "meta.json").read_text())["report_mode"] == "shadow"
