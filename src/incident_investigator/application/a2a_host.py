"""Hosts MAF agents as real A2A 1.0 servers and connects to them in-process.

Each agent is served by the official a2a-sdk request handler with MAF's `A2AExecutor`, as an ASGI
app. Callers use MAF's `A2AAgent` over `httpx.ASGITransport`: real A2A JSON-RPC, no sockets.
`IntentA2AExecutor` extends the documented executor to enforce the intent extension before the
agent runs.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from a2a.helpers import new_task_from_user_message
from a2a.server.agent_execution import RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentExtension, AgentInterface, AgentSkill, Part, Task, TaskState
from agent_framework import Content, Message, SupportsAgentRun
from agent_framework.a2a import A2AAgent, A2AExecutor
from starlette.applications import Starlette

from incident_investigator.application.intent import (
    INTENT_EXTENSION_URI,
    INTENT_MEDIA_TYPE,
    Intent,
    IntentError,
    dump_intent,
    parse_intent,
    render_intent,
)

IntentHook = Callable[[Intent], Awaitable[None]]
RejectHook = Callable[[str, str], Awaitable[None]]


def build_agent_card(name: str, description: str) -> AgentCard:
    return AgentCard(
        name=name,
        description=description,
        version="1.0.0",
        default_input_modes=[INTENT_MEDIA_TYPE],
        default_output_modes=["text/plain"],
        capabilities=AgentCapabilities(
            streaming=False,
            extensions=[
                AgentExtension(
                    uri=INTENT_EXTENSION_URI,
                    required=True,
                    description="Every message carries one performative with its required fields.",
                )
            ],
        ),
        supported_interfaces=[
            AgentInterface(url=f"http://{name}.agents.local/", protocol_binding="JSONRPC", protocol_version="1.0")
        ],
        skills=[AgentSkill(id=name, name=name, description=description, tags=["incident-investigation"])],
    )


def _intent_part(message) -> bytes | None:
    for part in message.parts:
        if part.media_type == INTENT_MEDIA_TYPE and part.WhichOneof("content") == "raw":
            return part.raw
    return None


class IntentA2AExecutor(A2AExecutor):
    """Rejects messages that break the intent extension; renders valid ones for the agent."""

    def __init__(self, agent: SupportsAgentRun, *, on_intent: IntentHook | None = None,
                 on_reject: RejectHook | None = None) -> None:
        super().__init__(agent)
        self._on_intent = on_intent
        self._on_reject = on_reject
        self._name = getattr(agent, "name", "agent")

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        message = context.message
        raw = _intent_part(message) if message is not None else None
        try:
            if raw is None:
                raise IntentError(f"Rejected: no {INTENT_MEDIA_TYPE} part; {INTENT_EXTENSION_URI} is required.")
            intent = parse_intent(raw)
        except IntentError as exc:
            await self._reject(context, event_queue, str(exc))
            return

        if self._on_intent:
            await self._on_intent(intent)
        # The agent reads text; give it the validated intent, rendered.
        del message.parts[:]
        message.parts.append(Part(text=render_intent(intent)))
        await super().execute(context, event_queue)

    async def _reject(self, context: RequestContext, event_queue: EventQueue, reason: str) -> None:
        if self._on_reject:
            await self._on_reject(self._name, reason)
        task = context.current_task or new_task_from_user_message(context.message)
        if context.current_task is None:
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, context.context_id or task.context_id)
        # MAF's client surfaces a finished task's artifacts, so the reason goes there as well.
        await updater.add_artifact([Part(text=reason)], name="rejection")
        await updater.reject(message=updater.new_agent_message([Part(text=reason)]))


def build_agent_app(agent: SupportsAgentRun, card: AgentCard, *, on_intent: IntentHook | None = None,
                    on_reject: RejectHook | None = None) -> Starlette:
    handler = DefaultRequestHandler(
        agent_executor=IntentA2AExecutor(agent, on_intent=on_intent, on_reject=on_reject),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    return Starlette(routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")])


@dataclass
class AgentEndpoint:
    """An in-process A2A agent: its card, its ASGI app and a MAF client bound to it."""

    card: AgentCard
    app: Starlette
    client: A2AAgent
    http: httpx.AsyncClient

    async def aclose(self) -> None:
        await self.http.aclose()


def connect_in_process(card: AgentCard, app: Starlette, *, timeout: float = 180.0) -> AgentEndpoint:
    base_url = card.supported_interfaces[0].url
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base_url, timeout=timeout)
    client = A2AAgent(name=card.name, agent_card=card, http_client=http)
    return AgentEndpoint(card=card, app=app, client=client, http=http)


def intent_message(intent: Intent) -> Message:
    """A MAF message whose only part is the intent, sent as an A2A raw part with the intent media type."""
    return Message(
        role="user",
        contents=[Content.from_data(data=dump_intent(intent), media_type=INTENT_MEDIA_TYPE)],
        additional_properties={"a2a": {"extension": INTENT_EXTENSION_URI, "performative": str(intent.performative)}},
    )


def intent_json(intent: Intent) -> dict:
    return json.loads(dump_intent(intent))


def task_outcome(response) -> tuple[str, str]:
    """The A2A task's final state name and its status message text, read from a MAF agent response."""
    raw = response.raw_representation
    tasks = [t for t in (raw if isinstance(raw, list) else [raw]) if isinstance(t, Task)]
    if not tasks:
        return "unknown", ""
    status = tasks[-1].status
    text = " ".join(p.text for p in status.message.parts if p.text) if status.HasField("message") else ""
    return TaskState.Name(status.state), text
