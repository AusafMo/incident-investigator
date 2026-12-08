"""Kubernetes objects through the official Kubernetes MCP server (containers/kubernetes-mcp-server).

The server runs with `read_only = true`, the `core` toolset, YAML list output and Secret reads denied. This
connector also refuses Secrets itself, so secret values never reach a model even if the server is misconfigured.

`object_changes` is derived from what the cluster actually keeps: each Deployment's ReplicaSets are its rollout
history (one per pod-template revision, created when that rollout started). Edits to ConfigMaps, Services,
NetworkPolicies, quotas and other objects leave no history in the Kubernetes API, so the result is always marked
PARTIAL and says so; an audit log or GitOps history would be needed for those.
"""

from typing import Any

import yaml

from incident_investigator.domain.evidence import Completeness, ErrorKind, Evidence, ToolResult
from incident_investigator.infrastructure.catalog import EMPTY, Catalog
from incident_investigator.infrastructure.connectors.base import PermanentError, _no_events
from incident_investigator.infrastructure.connectors.infrastructure.kubernetes import (
    KubernetesConnector,
    diff_lines,
    flatten,
)
from incident_investigator.infrastructure.connectors.mcp.queries import parse_ts
from incident_investigator.infrastructure.connectors.mcp.session import McpBacked, McpSource

KUBERNETES_TOOLS = frozenset({"resources_get", "resources_list"})

API_VERSIONS = {
    "deployment": ("apps/v1", "Deployment"), "replicaset": ("apps/v1", "ReplicaSet"),
    "statefulset": ("apps/v1", "StatefulSet"), "daemonset": ("apps/v1", "DaemonSet"),
    "configmap": ("v1", "ConfigMap"), "service": ("v1", "Service"), "pod": ("v1", "Pod"),
    "resourcequota": ("v1", "ResourceQuota"), "limitrange": ("v1", "LimitRange"),
    "persistentvolumeclaim": ("v1", "PersistentVolumeClaim"), "serviceaccount": ("v1", "ServiceAccount"),
    "networkpolicy": ("networking.k8s.io/v1", "NetworkPolicy"), "ingress": ("networking.k8s.io/v1", "Ingress"),
    "horizontalpodautoscaler": ("autoscaling/v2", "HorizontalPodAutoscaler"),
    "poddisruptionbudget": ("policy/v1", "PodDisruptionBudget"), "cronjob": ("batch/v1", "CronJob"),
    "job": ("batch/v1", "Job"),
}
HISTORY_NOTE = ("NOTE: change history comes from Deployment rollouts (ReplicaSet revisions) only; edits to "
                "ConfigMaps, Services, NetworkPolicies, quotas and other objects are not recorded by the "
                "Kubernetes API, so they cannot appear here. Use describe_object for their current spec.")
_VOLATILE_META = ("managedFields", "resourceVersion", "uid", "selfLink", "generation", "creationTimestamp")


def _items(text: Any) -> list[dict[str, Any]]:
    data = yaml.safe_load(text) if isinstance(text, str) else text
    if isinstance(data, dict):
        return data.get("items") or ([data] if "kind" in data else [])
    return [d for d in data or [] if isinstance(d, dict)]


def _template(rs: dict[str, Any]) -> dict[str, Any]:
    template = dict((rs.get("spec") or {}).get("template") or {})
    meta = dict(template.get("metadata") or {})
    labels = {k: v for k, v in (meta.get("labels") or {}).items() if k != "pod-template-hash"}
    if labels:
        meta["labels"] = labels
    else:
        meta.pop("labels", None)
    template["metadata"] = meta
    if not meta:
        template.pop("metadata")
    return template.get("spec", template) if set(template) == {"spec"} else template


class KubernetesMcpConnector(McpBacked, KubernetesConnector):
    name = "kubernetes-mcp"

    def __init__(self, source: McpSource, breakers, *, namespace: str = "default", catalog: Catalog = EMPTY,
                 attempts: int = 3, on_event=_no_events) -> None:
        KubernetesConnector.__init__(self, None, breakers=breakers, attempts=attempts, on_event=on_event)
        self.source = source
        self.namespace = namespace
        self.catalog = catalog

    def _namespace(self, service: str | None = None) -> str:
        entry = self.catalog.get(service) if service else None
        return entry.namespace if entry and entry.namespace else self.namespace

    async def describe_object(self, kind: str, name: str) -> ToolResult:
        args = {"kind": kind, "name": name}

        async def fetch() -> Evidence | None:
            key = kind.replace(" ", "").lower()
            if key == "secret":
                raise PermanentError(ErrorKind.INVALID_REQUEST,
                                     "Secrets are not readable by the investigator; describe the object that uses it")
            if key not in API_VERSIONS:
                raise PermanentError(ErrorKind.INVALID_REQUEST,
                                     f"unsupported kind {kind!r}; one of: " + ", ".join(v[1] for v in API_VERSIONS.values()))
            api_version, canonical = API_VERSIONS[key]
            source_name = self.catalog.to_source("kubernetes", name)
            try:
                text = await self.mcp_call("describe_object", "resources_get", {
                    "apiVersion": api_version, "kind": canonical, "name": source_name,
                    "namespace": self._namespace(name)})
            except PermanentError as exc:
                if "not found" in str(exc).lower():
                    return None
                raise
            items = _items(text)
            if not items:
                return None
            obj = items[0]
            meta = obj.get("metadata") or {}
            body = obj.get("data") if canonical == "ConfigMap" else obj.get("spec")
            lines = [f"{canonical}/{meta.get('name', name)} in namespace {meta.get('namespace', '?')} "
                     f"(generation {meta.get('generation', '?')}, live object)"]
            lines += [f"  {k}: {v}" for k, v in sorted(flatten(body or {}).items())][:60]
            record = {"kind": canonical, "name": meta.get("name", name), "namespace": meta.get("namespace"),
                      "spec": body or {}}
            return self.evidence(query=args, summary="\n".join(lines), records=[record])

        return await self.run("describe_object", args, fetch)

    async def object_changes(self, start: str, end: str, kind: str | None = None) -> ToolResult:
        start, end = self.settle(start, end)
        args = {"start": start, "end": end, "kind": kind}

        async def fetch() -> Evidence | None:
            if kind is not None and kind.replace(" ", "").lower() not in ("deployment", "replicaset"):
                raise PermanentError(ErrorKind.INVALID_REQUEST,
                                     f"change history for {kind} is not available from the Kubernetes API; "
                                     f"describe_object shows its current spec")
            t0, t1 = parse_ts(start), parse_ts(end)
            namespaces = sorted({self._namespace(s.name) for s in self.catalog.services} or {self.namespace})
            replica_sets: list[dict[str, Any]] = []
            for ns in namespaces:
                text = await self.mcp_call("object_changes", "resources_list",
                                           {"apiVersion": "apps/v1", "kind": "ReplicaSet", "namespace": ns})
                replica_sets += _items(text)
            by_owner: dict[str, list[tuple[int, Any, dict]]] = {}
            for rs in replica_sets:
                meta = rs.get("metadata") or {}
                owner = next((o["name"] for o in meta.get("ownerReferences") or [] if o.get("kind") == "Deployment"),
                             None)
                revision = (meta.get("annotations") or {}).get("deployment.kubernetes.io/revision")
                if owner is None or revision is None or not meta.get("creationTimestamp"):
                    continue
                by_owner.setdefault(owner, []).append((int(revision), parse_ts(str(meta["creationTimestamp"])), rs))
            changes = []
            for owner, revisions in by_owner.items():
                revisions.sort(key=lambda r: r[0])
                for (_, _, prev), (rev, created, cur) in zip(revisions, revisions[1:]):
                    before, after = _template(prev), _template(cur)
                    if t0 <= created <= t1 and before != after:
                        changes.append({"kind": "Deployment", "name": self.catalog.from_source("kubernetes", owner),
                                        "at": created.isoformat(), "revision": rev, "before": before, "after": after})
            changes.sort(key=lambda c: c["at"])
            if not changes:
                return None
            lines = []
            for c in changes:
                lines.append(f"{c['at'][:19]} {c['kind']}/{c['name']} rollout to revision {c['revision']}:")
                lines += [f"    {d}" for d in diff_lines(c["before"], c["after"])[:14]]
            lines.append(HISTORY_NOTE)
            return self.evidence(query={k: v for k, v in args.items() if v is not None}, summary="\n".join(lines),
                                 records=changes, completeness=Completeness.PARTIAL)

        return await self.run("object_changes", args, fetch)
