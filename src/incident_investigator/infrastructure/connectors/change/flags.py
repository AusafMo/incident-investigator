"""Feature-flag change history. Fixture-backed behind the connector interface."""

from datetime import datetime

from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector


class FlagsConnector(Connector):
    name = "flags"
    category = "change/flags"
    kind = SourceKind.FLAGS
    tags = ("feature flags", "rollout", "experiments", "changes")

    async def flag_history(self, start: str, end: str, service: str | None = None, flag: str | None = None) -> ToolResult:
        args = {"service": service, "flag": flag, "start": start, "end": end}

        async def fetch() -> Evidence | None:
            params = {k: v for k, v in args.items() if v is not None}
            body, _ = await self.get_json("flag_history", "/flags/history", params)
            changes = body.get("changes", [])
            if not changes:
                return None
            lines = []
            for c in changes:
                at = datetime.fromisoformat(c["at"].replace("Z", "+00:00"))
                pct = f" to {c['rollout_percent']}%" if c.get("rollout_percent") is not None else ""
                lines.append(f"{at:%Y-%m-%d %H:%M} {c['flag']} ({c['service']}) {c['action']}{pct} by {c['actor']}"
                             + (f": {c['note']}" if c.get("note") else ""))
            coverage = float(body.get("coverage", 1.0))
            return self.evidence(query=params, summary="\n".join(lines), records=changes,
                                 completeness=Completeness.PARTIAL if coverage < 1.0 else Completeness.COMPLETE)

        return await self.run("flag_history", args, fetch)
