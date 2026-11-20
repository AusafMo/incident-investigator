"""Run-level execution limits. Hitting any cap ends the run with whatever is known."""

from pydantic import BaseModel


class BudgetCaps(BaseModel):
    rounds: int = 3
    tool_calls: int = 40
    tokens: int = 800_000
    wall_seconds: float = 600.0
    web_searches: int = 2
    # A 4th round earned by progress (multi-agent only). Off for controlled comparisons.
    extension: bool = False


class BudgetUsage(BaseModel):
    rounds: int = 0
    tool_calls: int = 0
    tokens: int = 0
    wall_seconds: float = 0.0
    web_searches: int = 0

    def exceeded(self, caps: BudgetCaps) -> str | None:
        """The name of the first exhausted cap, or None. Rounds are checked before a new round starts."""
        if self.tool_calls >= caps.tool_calls:
            return "tool_calls"
        if self.tokens >= caps.tokens:
            return "tokens"
        if self.wall_seconds >= caps.wall_seconds:
            return "wall_seconds"
        return None

    def can_start_round(self, caps: BudgetCaps) -> bool:
        return self.rounds < caps.rounds and self.exceeded(caps) is None
