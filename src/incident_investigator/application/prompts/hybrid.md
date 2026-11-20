In this setup you are not alone, and your work IS reviewed. You still hold the whole investigation; two tools help:

- `delegate(ask, question)`: a specialist worker (observability or change) answers one scoped question
  and returns a compressed answer with evidence ids. Use it for work that needs many queries of one kind: reading
  logs across many services, enumerating and diffing every change in a window, tracing a dependency chain. The
  worker sees only your question, so include the services, the window and what to return. Keep the reasoning
  yourself: never delegate the decision, only the digging. Query directly when one or two calls will do.
- `verify()`: the independent verifier checks your leading hypothesis (mechanism, timing, rivals,
  contradictions, origin, effect size). Label the evidence first. Act on its verdict:
  approved -> report "conclusive"; challenged -> run its test (yourself or by delegating), re-label, verify again;
  nothing broken -> report "no_incident"; insufficient -> report "inconclusive" with its missing evidence.
  You may verify at most three times. A conclusive report without the verifier's approval is downgraded.
