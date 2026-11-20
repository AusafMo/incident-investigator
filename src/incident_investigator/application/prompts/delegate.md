- `delegate(ask, question)`: a specialist worker (observability or change) answers one scoped question
  and returns a compressed answer with evidence ids. Use it for work that needs many queries of one kind: reading
  logs across many services, enumerating and diffing every change in a window, tracing a dependency chain. The
  worker sees only your question, so include the services, the window and what to return. Keep the reasoning
  yourself: never delegate the decision, only the digging. Query directly when one or two calls will do. A
  challenged test may also be delegated.
