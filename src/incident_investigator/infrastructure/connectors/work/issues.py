"""Tickets and customer reports. Fixture-backed (issue-tracker-shaped) behind the connector interface."""

from datetime import datetime

from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector


class IssuesConnector(Connector):
    name = "issues"
    category = "work/issues"
    kind = SourceKind.TICKETS
    tags = ("tickets", "customer reports", "support")

    async def search_tickets(self, query: str, start: str, end: str) -> ToolResult:
        args = {"query": query, "start": start, "end": end}

        async def fetch() -> Evidence | None:
            body, _ = await self.get_json("search_tickets", "/tickets/search", {"q": query, "start": start, "end": end})
            tickets = body.get("tickets", [])
            if not tickets:
                return None
            lines = []
            for t in tickets:
                at = datetime.fromisoformat(t["created_at"].replace("Z", "+00:00"))
                lines.append(f"{t['id']} {at:%Y-%m-%d %H:%M} [{', '.join(t['labels'])}] {t['title']}: {t['body'][:240]}")
            coverage = float(body.get("coverage", 1.0))
            return self.evidence(query=args, summary="\n".join(lines), records=tickets,
                                 completeness=Completeness.PARTIAL if coverage < 1.0 else Completeness.COMPLETE)

        return await self.run("search_tickets", args, fetch)
