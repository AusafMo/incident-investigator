"""The multi-agent team's runtime: every role is a MAF agent served as a real A2A 1.0 server (a2a_host), and
intents travel as A2A messages over an in-process transport. Only the transport differs from the core
in-process runtime; retries, the nudge and the events are the same code.
"""

from agent_framework import Agent

from incident_investigator.experiments.a2a_host import (
    AgentEndpoint,
    build_agent_app,
    build_agent_card,
    connect_in_process,
    intent_message,
    task_outcome,
)
from incident_investigator.application.agents.roster import Role
from incident_investigator.application.agents.runtime import AgentFailure, AgentRuntime, ClientFactory
from incident_investigator.application.intent import Intent
from incident_investigator.experiments.roster import ROLES, SUBMIT_TOOL

__all__ = ["A2ARuntime", "AgentFailure", "ClientFactory"]


class A2ARuntime(AgentRuntime):
    ROLES = ROLES
    SUBMIT_TOOL = SUBMIT_TOOL

    def __init__(self, *args, **kwargs) -> None:
        self.endpoints: dict[str, AgentEndpoint] = {}
        super().__init__(*args, **kwargs)

    def _connect(self, name: str, role: Role, agent: Agent) -> None:
        card = build_agent_card(name, role.description)
        self.endpoints[name] = connect_in_process(card, build_agent_app(agent, card, on_reject=self._reject),
                                                  timeout=self.timeout)

    async def _send(self, name: str, intent: Intent) -> tuple[str, str, str]:
        response = await self.endpoints[name].client.run(intent_message(intent))
        state, detail = task_outcome(response)
        return state, detail, response.text

    async def aclose(self) -> None:
        for endpoint in self.endpoints.values():
            await endpoint.aclose()
