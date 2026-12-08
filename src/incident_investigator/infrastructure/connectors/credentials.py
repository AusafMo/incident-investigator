"""Fail-closed check that every live credential is read-only, before its source is offered to agents.

    Grafana     the service account's effective permissions (GET /api/access-control/user/permissions,
                through mcp-grafana's read-only `grafana_api_request`, so the token stays in the MCP server):
                any action other than read/list/get/query/access means write power.
    Kubernetes  SelfSubjectAccessReview (the API behind `kubectl auth can-i`) with the official client, for
                create/update/patch/delete on deployments, pods and configmaps, and get on secrets.
    GitHub      a classic token's scopes (X-OAuth-Scopes); a fine-grained token is probed with two requests the
                API rejects as invalid (empty bodies, so nothing can be created): 422 means the token may write,
                403/404 means it may not.

A source whose credential may write, or whose permissions cannot be determined, is removed from the data plane
(its tools disappear) with a logged reason. ALLOW_WRITE_CREDENTIALS=true keeps it, with a loud warning.
"""

import asyncio
import logging
from pathlib import Path

import httpx
from pydantic import BaseModel

from incident_investigator.config import Settings
from incident_investigator.infrastructure.catalog import Catalog

log = logging.getLogger(__name__)

READ_VERBS = {"read", "list", "get", "query", "access", "explore", "search", "view", "watch"}
K8S_WRITES = [(verb, group, resource) for group, resource in (("apps", "deployments"), ("", "pods"), ("", "configmaps"))
              for verb in ("create", "update", "patch", "delete")] + [("get", "", "secrets")]


class CredentialCheck(BaseModel):
    source: str
    read_only: bool
    kept: bool
    reason: str


# --- Grafana -----------------------------------------------------------------------------------------------
async def grafana_write_actions(source) -> list[str]:
    """Write actions the Grafana identity behind the MCP server holds. Raises if they cannot be read."""
    body = await source.call("grafana_api_request", {"endpoint": "/api/access-control/user/permissions",
                                                     "method": "GET"})
    if isinstance(body, dict) and "status" in body and "data" in body:  # mcp-grafana's response envelope
        if body["status"] != 200:
            raise ValueError(f"Grafana answered HTTP {body['status']}")
        body = body["data"]
    if not isinstance(body, dict) or not body:
        raise ValueError("Grafana returned no permissions for this identity")
    return sorted(a for a in body if a.rsplit(":", 1)[-1] not in READ_VERBS)


# --- Kubernetes --------------------------------------------------------------------------------------------
def kubernetes_write_access(kubeconfig: Path | None, namespace: str) -> list[str]:
    """`verb resource` pairs the kubeconfig's identity is allowed in `namespace` (SelfSubjectAccessReview)."""
    try:
        from kubernetes import client, config
    except ModuleNotFoundError as exc:  # fails closed: the source is dropped with this reason
        raise RuntimeError("the kubernetes package is not installed (the kubernetes or server extra)") from exc

    api_client = config.new_client_from_config(config_file=str(kubeconfig) if kubeconfig else None)
    try:
        api = client.AuthorizationV1Api(api_client)
        allowed = []
        for verb, group, resource in K8S_WRITES:
            review = client.V1SelfSubjectAccessReview(spec=client.V1SelfSubjectAccessReviewSpec(
                resource_attributes=client.V1ResourceAttributes(namespace=namespace, verb=verb, group=group,
                                                                resource=resource)))
            if api.create_self_subject_access_review(review).status.allowed:
                allowed.append(f"{verb} {resource}")
        return allowed
    finally:
        api_client.close()


# --- GitHub ------------------------------------------------------------------------------------------------
async def github_write_access(http: httpx.AsyncClient, repos: list[str]) -> list[str]:
    """What the token in `http` may write. Classic tokens: write scopes. Fine-grained: invalid-request probes."""
    response = await http.get("/rate_limit")
    if response.status_code == 401:
        raise ValueError("GitHub rejected the token")
    scopes = response.headers.get("x-oauth-scopes")
    if scopes is not None:  # classic token (an empty header means no scopes: public read-only)
        return sorted(s for s in (x.strip() for x in scopes.split(",")) if s and not s.startswith("read:"))
    writes = []
    for repo in repos[:1]:
        for what, path in (("deployments", f"/repos/{repo}/deployments"), ("contents", f"/repos/{repo}/git/refs")):
            status = (await http.post(path, json={})).status_code
            if status == 422:
                writes.append(f"{what}:write on {repo}")
            elif status not in (403, 404):
                raise ValueError(f"could not tell whether the token may write {what} on {repo} (HTTP {status})")
    return writes


# --- Enforcement -------------------------------------------------------------------------------------------
async def enforce_read_only(plane, settings: Settings, catalog: Catalog) -> list[CredentialCheck]:
    """Check each live source's credential; drop sources that may write or cannot be checked (fail closed)."""
    override = settings.allow_write_credentials
    checks: list[CredentialCheck] = []

    def decide(name: str, problem: str | None, drop) -> None:
        if problem is None:
            checks.append(CredentialCheck(source=name, read_only=True, kept=True, reason="read-only"))
            return
        if override:
            log.warning("!!! ALLOW_WRITE_CREDENTIALS=true: keeping %s although %s. Agents only call read-only "
                        "tools, but this credential could change production. !!!", name, problem)
            checks.append(CredentialCheck(source=name, read_only=False, kept=True, reason=problem))
            return
        log.error("Refusing the %s source: %s. Use a read-only credential (docs/CONNECTORS.md) or set "
                  "ALLOW_WRITE_CREDENTIALS=true to override.", name, problem)
        drop()
        checks.append(CredentialCheck(source=name, read_only=False, kept=False, reason=problem))

    grafana = next((s for s in plane._mcp if s.name == "grafana"), None)
    if grafana is not None:
        try:
            writes = await grafana_write_actions(grafana)
            problem = f"the Grafana identity holds write permissions ({', '.join(writes[:5])}...)" if writes else None
        except Exception as exc:  # noqa: BLE001 - any failure to verify fails closed
            problem = f"its Grafana permissions could not be checked ({_safe(exc)})"

        def drop_grafana() -> None:
            plane.metrics = plane.logs = plane.traces = None
        decide("grafana", problem, drop_grafana)

    if plane.kubernetes is not None and any(s.name == "kubernetes" for s in plane._mcp):
        problem = None
        if settings.kubernetes_mcp_url and settings.kubeconfig is None:
            problem = ("the Kubernetes MCP server's permissions cannot be checked: set KUBECONFIG to the kubeconfig "
                       "it uses")
        else:
            try:
                allowed = await asyncio.to_thread(kubernetes_write_access, settings.kubeconfig,
                                                  settings.kubernetes_namespace)
                if allowed:
                    problem = "the Kubernetes identity may " + ", ".join(allowed)
            except Exception as exc:  # noqa: BLE001
                problem = f"its Kubernetes permissions could not be checked ({_safe(exc)})"

        def drop_kubernetes() -> None:
            plane.kubernetes = None
        decide("kubernetes", problem, drop_kubernetes)

    if plane.deploys is not None and settings.github_token is not None:
        http = plane.deploys.http
        try:
            writes = await github_write_access(http, sorted(set(catalog.repos().values())))
            problem = f"the GitHub token may write ({', '.join(writes)})" if writes else None
        except Exception as exc:  # noqa: BLE001
            problem = f"its GitHub permissions could not be checked ({_safe(exc)})"

        def drop_github() -> None:
            plane.deploys = plane.diffs = None
        decide("github", problem, drop_github)
    return checks


def _safe(exc: Exception) -> str:
    """Exception text without anything that could carry a credential (only the type and a short message)."""
    text = str(exc).split("\n")[0][:160]
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__
