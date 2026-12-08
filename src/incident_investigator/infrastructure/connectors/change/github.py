"""Deployments and code/config diffs over the GitHub REST API.

Deployment statuses matter: a pipeline's "success" time is when checks finished, while "in_progress"
is when the rollout started. Both are reported so agents can tell them apart.
"""

from datetime import datetime

from incident_investigator.domain.evidence import Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector, hhmm


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class GitHubDeploymentsConnector(Connector):
    name = "github-deployments"
    category = "change/deploys"
    kind = SourceKind.DEPLOYS
    tags = ("deploys", "releases", "rollouts", "changes")

    def __init__(self, *args, repos: dict[str, str], **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.repos = repos  # service -> "owner/repo"

    async def list_deployments(self, service: str, start: str, end: str) -> ToolResult:
        start, end = self.settle(start, end)
        args = {"service": service, "start": start, "end": end}

        async def fetch() -> Evidence | None:
            repo = self.repos.get(service)
            if repo is None:
                return None
            deployments, _ = await self.get_json("list_deployments", f"/repos/{repo}/deployments",
                                                 {"environment": "production", "per_page": 50})
            t0, t1 = _dt(start), _dt(end)
            ordered = sorted(deployments, key=lambda d: d["created_at"])
            previous = {d["id"]: (ordered[i - 1]["ref"] if i else None) for i, d in enumerate(ordered)}
            in_window = [d for d in deployments if t0 <= _dt(d["created_at"]) <= t1]
            if not in_window:
                return None
            lines, records = [], []
            for d in sorted(in_window, key=lambda d: d["created_at"]):
                statuses, _ = await self.get_json("list_deployments", f"/repos/{repo}/deployments/{d['id']}/statuses")
                timeline = ", ".join(f"{s['state']} {hhmm(_dt(s['created_at']), with_date=True)}"
                                     for s in sorted(statuses, key=lambda s: s["created_at"]))
                prev = f", previous {previous[d['id']]}" if previous.get(d["id"]) else ""
                lines.append(f"{d['ref']} ({d['sha'][:7]}{prev}) created {hhmm(_dt(d['created_at']))} by "
                             f"{d['creator']['login']}: {timeline}. {d['description']}".strip())
                records.append({**d, "statuses": statuses})
            return self.evidence(query=args, summary="\n".join(lines), records=records)

        return await self.run("list_deployments", args, fetch)


class GitHubCompareConnector(Connector):
    name = "github-compare"
    category = "change/config"
    kind = SourceKind.CONFIG
    tags = ("config", "diff", "code", "schema", "changes")

    def __init__(self, *args, repos: dict[str, str], **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.repos = repos

    async def compare_versions(self, service: str, base: str, head: str) -> ToolResult:
        args = {"service": service, "base": base, "head": head}

        async def fetch() -> Evidence | None:
            repo = self.repos.get(service)
            if repo is None:
                return None
            body, _ = await self.get_json("compare_versions", f"/repos/{repo}/compare/{base}...{head}")
            files = body.get("files", [])
            if not files:
                return None
            lines = [f"{base}...{head}: {len(body.get('commits', []))} commits, {len(files)} files changed"]
            for c in body.get("commits", [])[:5]:
                lines.append(f"  commit {c['sha'][:7]}: {c['commit']['message']}")
            for f in files:
                patch = "\n".join(f["patch"].splitlines()[:12])
                lines.append(f"--- {f['filename']} ({f['status']})\n{patch}")
            return self.evidence(query=args, summary="\n".join(lines), records=files)

        return await self.run("compare_versions", args, fetch)
