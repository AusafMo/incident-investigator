"""The fix-PR dry run writes the gate's decision (and for tiers 1-2 the patch) and returns the report section."""

import json
from datetime import UTC, datetime

from incident_investigator.application.fix.dry_run import last_critic_verdict, plan_and_write
from incident_investigator.application.run_context import EventBus
from tests.application.test_fix_gate import IMPACT, diff, report


class Store:
    def __init__(self):
        self.files = {}

    def write_json(self, name, data):
        self.files[name] = json.dumps(data)

    def write_text(self, name, text):
        self.files[name] = text


def test_critic_verdict_from_events_or_dicts():
    bus = EventBus("r")
    bus.emit("critic_verdict", decision="challenge")
    bus.emit("critic_verdict", decision="approve")
    assert last_critic_verdict(bus.events) == "approve"
    assert last_critic_verdict([{"type": "critic_verdict", "payload": {"decision": "challenge"}}]) == "challenge"
    assert last_critic_verdict([]) is None


def test_plan_is_written_and_nothing_else():
    store = Store()
    events = [{"type": "critic_verdict", "payload": {"decision": "approve"}}]
    _, section = plan_and_write(store, report(), {"a": diff()}, IMPACT, events)
    assert set(store.files) == {"fix.json", "fix.patch"}
    assert json.loads(store.files["fix.json"])["tier"] == 1
    assert "+HTTP_CLIENT_TIMEOUT_MS=3000" in store.files["fix.patch"] and "Nothing was sent" in section


def test_no_critic_means_no_pr():
    store = Store()
    _, section = plan_and_write(store, report(), {"a": diff()}, datetime(2027, 1, 21, 21, tzinfo=UTC), [])
    assert json.loads(store.files["fix.json"])["pr"] is False and "No fix PR" in section and "fix.patch" not in store.files


async def test_a_failing_planner_does_not_cost_the_run_its_files(tmp_path, monkeypatch):
    from incident_investigator.application.fix import dry_run
    from incident_investigator.application.service import investigate
    from tests.application.harness import offline_settings
    from tests.application.test_orchestrator import factory, multi_routes
    from tests.worlds import write_world

    def boom(*args, **kwargs):
        raise ValueError("odd evidence")

    monkeypatch.setattr(dry_run, "plan_and_write", boom)
    settings = offline_settings(tmp_path)
    result = await investigate(write_world(tmp_path / "w"), settings, system="multi-agent",
                               client_factory=factory(multi_routes()))
    d = result.run_dir
    assert {"report.json", "report.md", "state.json", "slack.json", "faults.json"} <= {p.name for p in d.iterdir()}
    assert json.loads((d / "fix.json").read_text())["error"] == "ValueError: odd evidence"
    assert "the fix planner failed" in (d / "report.md").read_text()
