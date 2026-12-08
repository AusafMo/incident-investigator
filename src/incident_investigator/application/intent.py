"""The A2A intent extension: every agent message carries exactly one performative and its required fields.

A2A has no field for intent, so it travels as a declared extension in a JSON part. Messages that are
vague (no concrete question, no done criteria) fail validation and are rejected by the receiving agent.
Performatives follow FIPA-ACL speech acts.
"""

import json
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

INTENT_EXTENSION_URI = "urn:incident-investigator:a2a:intent:v1"
INTENT_MEDIA_TYPE = "application/vnd.incident-investigator.intent+json"

NonEmpty = Annotated[str, Field(min_length=3)]
# Hypothesis ids (H1), contradiction ids (C-1a2b3c) and other short references.
Ref = Annotated[str, Field(min_length=2)]


class Performative(StrEnum):
    REQUEST_EVIDENCE = "REQUEST_EVIDENCE"
    INFORM = "INFORM"
    PROPOSE_HYPOTHESES = "PROPOSE_HYPOTHESES"
    CHALLENGE = "CHALLENGE"
    APPROVE = "APPROVE"
    QUERY = "QUERY"
    REFUSE = "REFUSE"
    FAILURE = "FAILURE"


# Recipients that query data sources; the others only read and write the shared state.
DATA_ROLES = frozenset({"observability", "change", "reconciler"})


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_calls: int = Field(ge=1, le=20)
    seconds: int = Field(ge=5, le=600)


class _Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sender: NonEmpty
    recipient: NonEmpty
    incident_id: NonEmpty
    round: int = Field(default=1, ge=1)
    task_id: str | None = None


class RequestEvidence(_Envelope):
    performative: Literal[Performative.REQUEST_EVIDENCE] = Performative.REQUEST_EVIDENCE
    question: NonEmpty
    discriminates: list[str] = Field(min_length=1)
    expected_output: NonEmpty
    done_criteria: NonEmpty
    budget: Budget


class Inform(_Envelope):
    performative: Literal[Performative.INFORM] = Performative.INFORM
    answer: NonEmpty
    reasoning: NonEmpty
    verification: NonEmpty
    evidence_refs: list[str] = Field(default_factory=list)


class ProposeHypotheses(_Envelope):
    performative: Literal[Performative.PROPOSE_HYPOTHESES] = Performative.PROPOSE_HYPOTHESES
    ranked: list[str] = Field(min_length=1)
    untested_competitors: list[str] = Field(default_factory=list)
    note: str = ""
    leader: str | None = None
    falsifier: str = ""
    next_test: str = ""


class Challenge(_Envelope):
    performative: Literal[Performative.CHALLENGE] = Performative.CHALLENGE
    target: Ref
    gap: NonEmpty
    question: NonEmpty
    refutes_if: NonEmpty
    blocking: bool = True


class Approve(_Envelope):
    performative: Literal[Performative.APPROVE] = Performative.APPROVE
    target: Ref
    checks: dict[str, bool | int | float | str]


class Query(_Envelope):
    performative: Literal[Performative.QUERY] = Performative.QUERY
    question: NonEmpty


class Refuse(_Envelope):
    performative: Literal[Performative.REFUSE, Performative.FAILURE]
    reason: NonEmpty
    partial: str = ""


Intent = Annotated[
    RequestEvidence | Inform | ProposeHypotheses | Challenge | Approve | Query | Refuse,
    Field(discriminator="performative"),
]
_adapter: TypeAdapter[Intent] = TypeAdapter(Intent)


class IntentError(ValueError):
    """A message failed intent validation. The text is safe to send back to the sender."""


def parse_intent(raw: bytes | str | dict) -> Intent:
    try:
        data = json.loads(raw) if isinstance(raw, (bytes, str)) else raw
        return _adapter.validate_python(data)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise IntentError(f"Rejected: message does not satisfy {INTENT_EXTENSION_URI}. {exc}") from exc


def dump_intent(intent: Intent) -> bytes:
    return intent.model_dump_json(exclude_defaults=False).encode()


def intent_json(intent: Intent) -> dict:
    return json.loads(dump_intent(intent))


def render_intent(intent: Intent) -> str:
    """The prompt the receiving agent sees. Same fields, laid out for a model to read."""
    lines = [f"{intent.performative} from {intent.sender} (incident {intent.incident_id}, round {intent.round})"]
    skip = {"performative", "sender", "recipient", "incident_id", "round", "task_id"}
    for name, value in intent.model_dump(exclude=skip).items():
        if value in (None, "", [], {}):
            continue
        label = name.replace("_", " ").capitalize()
        if name == "budget":
            # Only data queries are budgeted; a reasoning agent once read "tool_calls: 1" as one call in total.
            value = (f"up to {value['tool_calls']} data queries, about {value['seconds']} s (view_state, state "
                     f"writes and your submit tool are not counted)" if intent.recipient in DATA_ROLES else
                     "no data queries in this task; view_state, state writes and your submit tool are not limited")
        elif isinstance(value, list):
            value = ", ".join(map(str, value))
        elif isinstance(value, dict):
            value = ", ".join(f"{k}={v}" for k, v in value.items())
        lines.append(f"{label}: {value}")
    return "\n".join(lines)
