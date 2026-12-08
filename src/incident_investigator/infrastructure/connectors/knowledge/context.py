"""System context: topology, owners, SLOs, runbooks and normal baselines.

Consumed as a snapshot that is assumed current. Keeping it fresh is the job of a separate
knowledge-sync integration, which is designed but not built.
"""

from incident_investigator.domain.evidence import Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector


class ContextConnector(Connector):
    name = "context"
    category = "knowledge/context"
    kind = SourceKind.CONTEXT
    tags = ("topology", "dependencies", "owners", "baselines", "slo", "runbooks")

    async def topology(self, service: str, depth: int = 1) -> ToolResult:
        args = {"service": service, "depth": depth}

        async def fetch() -> Evidence | None:
            body, _ = await self.get_json("topology", "/context/topology", args)
            services = body.get("services", [])
            if not services:
                return None
            lines = [f"{s['name']} (owner {s['owner']}, tier {s['tier']}) -> "
                     f"{', '.join(s['depends_on']) or 'no dependencies'}" for s in services]
            return self.evidence(query=args, summary="\n".join(lines), records=services)

        return await self.run("topology", args, fetch)

    async def baselines(self, service: str) -> ToolResult:
        args = {"service": service}

        async def fetch() -> Evidence | None:
            body, _ = await self.get_json("baselines", "/context/baselines", args)
            if not body.get("baselines") and not body.get("runbook"):
                return None
            lines = [f"normal {k}: {v:g}" for k, v in sorted(body.get("baselines", {}).items())]
            if body.get("slo"):
                lines.append(f"SLO: {body['slo']}")
            if body.get("runbook"):
                lines.append(f"runbook: {body['runbook']}")
            return self.evidence(query=args, summary="\n".join(lines), records=[body])

        return await self.run("baselines", args, fetch)


class KnowledgeContextConnector(Connector):
    """The same tools, served from the knowledge base's `services` collection instead of a fixture API."""

    name = "context"
    category = "knowledge/context"
    kind = SourceKind.CONTEXT
    tags = ContextConnector.tags

    def __init__(self, *args, kb, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.kb = kb

    async def topology(self, service: str, depth: int = 1) -> ToolResult:
        args = {"service": service, "depth": depth}

        async def fetch() -> Evidence | None:
            services = await self.kb.topology(service, depth)
            if not services:
                return None
            lines = [f"{s['name']} (owner {s['owner']}, tier {s['tier']}) -> "
                     f"{', '.join(s['depends_on']) or 'no dependencies'}" for s in services]
            # Bookkeeping (store ids, when the snapshot was synced) is left out: the evidence id hashes the records,
            # and a wall-clock field would give the same topology a different id in every run.
            records = [{k: v for k, v in s.items() if not k.startswith("_") and k != "synced_at"} for s in services]
            return self.evidence(query=args, summary="\n".join(lines), records=records)

        return await self.run("topology", args, fetch)

    async def baselines(self, service: str) -> ToolResult:
        args = {"service": service}

        async def fetch() -> Evidence | None:
            doc = await self.kb.service(service)
            if not doc or (not doc.get("baselines") and not doc.get("runbook")):
                return None
            lines = [f"normal {k}: {v:g}" for k, v in sorted(doc.get("baselines", {}).items())]
            if doc.get("slo"):
                lines.append(f"SLO: {doc['slo']}")
            if doc.get("runbook"):
                lines.append(f"runbook: {doc['runbook']}")
            record = {"service": service, "baselines": doc.get("baselines", {}), "slo": doc.get("slo"),
                      "runbook": doc.get("runbook")}
            return self.evidence(query=args, summary="\n".join(lines), records=[record])

        return await self.run("baselines", args, fetch)

    async def find_services(self, query: str, limit: int = 8) -> ToolResult:
        """Fuzzy search over the catalogue: exact and partial name matches, then close spellings."""
        import difflib

        args = {"query": query}

        async def fetch() -> Evidence | None:
            services = await self.kb.store.find("services", limit=10_000)
            names = [s["name"] for s in services]
            q = query.lower().strip()
            hits = [n for n in names if q in n.lower() or n.lower() in q]
            hits += [n for n in difflib.get_close_matches(q, names, n=limit, cutoff=0.5) if n not in hits]
            words = set(q.replace("-", " ").split())
            hits += [n for n in names if words & set(n.lower().replace("-", " ").split()) and n not in hits]
            if not hits:
                return None
            by_name = {s["name"]: s for s in services}
            lines = [f"{n} (owner {by_name[n]['owner']}) -> {', '.join(by_name[n].get('depends_on', [])) or 'no known dependencies'}"
                     for n in hits[:limit]]
            return self.evidence(query=args, summary="\n".join(lines), records=hits[:limit])

        return await self.run("find_services", args, fetch)
