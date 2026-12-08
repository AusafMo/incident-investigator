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


class KnowledgeHistoryConnector(Connector):
    """Similar incidents and lessons from the knowledge base. Still a hint, never proof."""

    name = "incident-history"
    category = "knowledge/incidents"
    kind = SourceKind.HISTORY
    tags = IncidentHistoryConnector.tags

    def __init__(self, *args, kb, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.kb = kb

    async def similar_incidents(self, query: str, service: str | None = None) -> ToolResult:
        args = {"query": query, "service": service}

        async def fetch() -> Evidence | None:
            from incident_investigator.infrastructure.knowledge.base import describe_investigation

            items = await self.kb.similar(query, service)
            lessons = await self.kb.lessons(service) if service else []
            if not items and not lessons:
                return None
            lines = [describe_investigation(d) for d in items]
            lines += [f"unconfirmed lesson for {l['service']} (from an earlier run on {l['incident_id']}): {l['lesson']}"
                      for l in lessons]
            records = [{k: v for k, v in d.items() if not k.startswith("_") and k != "confirmed_by"} for d in items + lessons]
            return self.evidence(query=args, summary="\n".join(lines), records=records)

        return await self.run("similar_incidents", args, fetch)
