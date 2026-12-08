"""The shipped examples stay valid: the service catalogue loads, the RBAC manifest only binds the read-only role."""

from pathlib import Path

import yaml

from incident_investigator.infrastructure.catalog import Catalog

ROOT = Path(__file__).resolve().parents[2]


def test_example_catalog_loads_and_maps_labels():
    catalog = Catalog.load(ROOT / "services.example.yaml")
    assert catalog.get("checkout") is not None
    assert catalog.to_source("metrics", "checkout") == "checkout-api"
    assert catalog.from_source("kubernetes", "postgres-primary") == "postgres"
    assert catalog.to_source("logs", "inventory") == "inventory"  # no mapping: the catalogue name
    assert catalog.repos() == {"checkout": "example-org/checkout", "payments": "example-org/payments"}


def test_rbac_example_binds_only_view():
    docs = list(yaml.safe_load_all((ROOT / "deploy/kubernetes/rbac.yaml").read_text()))
    bindings = [d for d in docs if d["kind"] in ("RoleBinding", "ClusterRoleBinding")]
    assert bindings and all(b["roleRef"] == {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole",
                                             "name": "view"} for b in bindings)
    assert not any(d["kind"] in ("Role", "ClusterRole") for d in docs)  # no custom rules to drift
