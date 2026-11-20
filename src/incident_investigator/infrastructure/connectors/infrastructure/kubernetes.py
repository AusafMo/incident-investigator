"""Kubernetes object specs and the changes between their versions. Fixture-backed behind the connector interface.

A real deployment would read these from the Kubernetes API (and an audit log or GitOps history for changes).
"""

from typing import Any

from incident_investigator.domain.evidence import Completeness, Evidence, SourceKind, ToolResult
from incident_investigator.infrastructure.connectors.base import Connector, PermanentError


def flatten(value: Any, prefix: str = "") -> dict[str, str]:
    if isinstance(value, dict):
        out: dict[str, str] = {}
        for k, v in value.items():
            out |= flatten(v, f"{prefix}.{k}" if prefix else str(k))
        return out
    if isinstance(value, list):
        out = {}
        for i, v in enumerate(value):
            key = v.get("name", i) if isinstance(v, dict) else i
            out |= flatten(v, f"{prefix}[{key}]")
        return out
    return {prefix: str(value)}


def diff_lines(before: dict, after: dict) -> list[str]:
    a, b = flatten(before), flatten(after)
    lines = [f"- {k}: {a[k]}" for k in sorted(a) if k not in b or a[k] != b[k]]
    lines += [f"+ {k}: {b[k]}" for k in sorted(b) if k not in a or a[k] != b[k]]
    return lines


class KubernetesConnector(Connector):
    name = "kubernetes"
    category = "infrastructure/kubernetes"
    kind = SourceKind.CONFIG
    tags = ("kubernetes", "env vars", "ports", "resources", "quotas", "network policies", "config")

    async def describe_object(self, kind: str, name: str) -> ToolResult:
        args = {"kind": kind, "name": name}

        async def fetch() -> Evidence | None:
            try:
                body, _ = await self.get_json("describe_object", "/k8s/objects", args)
            except PermanentError as exc:
                if "Not Found" in str(exc):
                    return None
                raise
            obj = body["object"]
            lines = [f"{obj['kind']}/{obj['name']} as of {obj['at'][:19]} ({body['versions']} versions observed)"]
            lines += [f"  {k}: {v}" for k, v in sorted(flatten(obj["spec"]).items())][:60]
            return self.evidence(query=args, summary="\n".join(lines), records=[obj])

        return await self.run("describe_object", args, fetch)

    async def object_changes(self, start: str, end: str, kind: str | None = None) -> ToolResult:
        args = {"start": start, "end": end, "kind": kind}

        async def fetch() -> Evidence | None:
            params = {k: v for k, v in args.items() if v is not None}
            body, _ = await self.get_json("object_changes", "/k8s/changes", params)
            changes = body.get("changes", [])
            if not changes:
                return None
            lines = []
            for c in changes:
                lines.append(f"{c['at'][:19]} {c['kind']}/{c['name']} changed:")
                lines += [f"    {l}" for l in diff_lines(c["before"], c["after"])[:14]]
            coverage = float(body.get("coverage", 1.0))
            return self.evidence(query=params, summary="\n".join(lines), records=changes,
                                 completeness=Completeness.PARTIAL if coverage < 1.0 else Completeness.COMPLETE)

        return await self.run("object_changes", args, fetch)
