"""Past incidents. A hint, never proof: reliability 0.4, and agents are told so."""

from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector


class IncidentHistoryConnector(Connector):
    name = "incident-history"
    category = "knowledge/incidents"
    kind = SourceKind.HISTORY
    tags = ("history", "postmortems", "similar incidents")

    async def similar_incidents(self, query: str, service: str | None = None) -> ToolResult:
        args = {"query": query, "service": service}

        async def fetch() -> Evidence | None:
            params = {"q": query, **({"service": service} if service else {})}
            body, _ = await self.get_json("similar_incidents", "/incidents/similar", params)
            items = body.get("incidents", [])
            if not items:
                return None
            lines = [f"{i['id']} ({i['date'][:10]}, {', '.join(i['services'])}) {i['title']}: root cause: "
                     f"{i['root_cause']}" for i in items]
            coverage = float(body.get("coverage", 1.0))
            return self.evidence(query=args, summary="\n".join(lines), records=items,
                                 completeness=Completeness.PARTIAL if coverage < 1.0 else Completeness.COMPLETE)

        return await self.run("similar_incidents", args, fetch)
