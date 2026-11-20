"""Leaked DeepSeek tool-call markup is turned back into function calls that MAF executes."""

from agent_framework import Agent

from incident_investigator.infrastructure.llm.dsml import DsmlRepair, parse_invocations
from incident_investigator.infrastructure.llm.scripted import ScriptedChatClient, last_tool_result, say

LEAK = ('Recording the contradiction.\n<｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="flag_contradiction">\n'
        '<｜｜DSML｜｜ parameter name="evidence_ids" string="false">["ev:alert-7c2e2bd1", "ev:met-1871761a"]'
        '</｜｜DSML｜｜ parameter>\n<｜｜DSML｜｜ parameter name="description" string="true">Errors start before '
        'the deploy record</｜｜DSML｜｜ parameter>\n</｜｜DSML｜｜ invoke>\n</｜｜DSML｜｜ calls>')


def test_parse_invocations():
    assert parse_invocations(LEAK) == [("flag_contradiction", {
        "evidence_ids": ["ev:alert-7c2e2bd1", "ev:met-1871761a"],
        "description": "Errors start before the deploy record"})]


def test_truncated_markup_is_left_alone():
    assert parse_invocations(LEAK[:120]) == []


async def test_leaked_call_is_executed_by_the_tool_loop():
    seen = []

    def flag_contradiction(description: str, evidence_ids: list[str]) -> str:
        """Flag a contradiction."""
        seen.append((description, evidence_ids))
        return "flagged C-1"

    def respond(messages):
        return say("done") if last_tool_result(messages) else say(LEAK)

    repair = DsmlRepair()
    agent = Agent(ScriptedChatClient(respond, middleware=[repair]), tools=[flag_contradiction])
    result = await agent.run("go")
    assert seen == [("Errors start before the deploy record", ["ev:alert-7c2e2bd1", "ev:met-1871761a"])]
    assert repair.repaired == 1 and result.text.endswith("done")
