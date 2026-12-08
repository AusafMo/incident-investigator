"""A human's verdict on one finished run: was the named cause right, and if not, what was it."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from incident_investigator.domain.taxonomy import FaultCategory

FeedbackVerdict = Literal["correct", "wrong", "partly"]


class ActualCause(BaseModel):
    service: str = Field(min_length=1, max_length=200)
    category: FaultCategory
    note: str = Field(default="", max_length=2000)


class FeedbackIn(BaseModel):
    verdict: FeedbackVerdict
    # The cause as the human knows it. Only meaningful with "wrong" or "partly".
    actual_cause: ActualCause | None = None
    # A name or an email for the record. Kept out of what the model sees; restricted so it cannot carry prose.
    by: str | None = Field(default=None, max_length=64, pattern=r"^[\w .@+-]*$")


class Learning(BaseModel):
    """What the feedback did to the knowledge base, so the caller (and the page) can say so plainly."""

    written: bool = False
    action: str = "none"  # confirmed | corrected | disputed | none
    reason: str = ""


class Feedback(FeedbackIn):
    run_id: str
    at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    learning: Learning = Field(default_factory=Learning)

    @property
    def corrected(self) -> bool:
        return self.verdict in ("wrong", "partly") and self.actual_cause is not None
