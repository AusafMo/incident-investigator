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
