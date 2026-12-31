"""What the shared parts in components/ need from the kustomizations that list them."""

from functools import lru_cache
from pathlib import Path
import subprocess

import yaml

ROOT = Path(__file__).resolve().parents[2]


@lru_cache
def flux_rows():
    """Every object of every Flux Kustomization path in clusters/homelab."""
    paths = sorted({row["spec"]["path"] for f in (ROOT / "clusters/homelab").glob("*.yaml")
                    for row in yaml.safe_load_all(f.read_text(encoding="utf-8"))
                    if row and row["kind"] == "Kustomization"})
    rows = []
    for path in paths:
        result = subprocess.run(["kustomize", "build", path], cwd=ROOT, capture_output=True,
                                text=True, encoding="utf-8", timeout=120, check=True)
        rows += [row for row in yaml.safe_load_all(result.stdout) if row]
    return rows


def test_namespaces_are_named_and_never_pruned():
    # components/namespace has no name of its own: without `namespace:` its placeholder stays.
    placeholder = yaml.safe_load((ROOT / "components/namespace/namespace.yaml").read_text(encoding="utf-8"))
    namespaces = [row["metadata"] for row in flux_rows() if row["kind"] == "Namespace"]
    names = [meta["name"] for meta in namespaces]
    assert len(names) >= 30
    assert len(names) == len(set(names))
    assert placeholder["metadata"]["name"] not in names
    assert [meta["name"] for meta in namespaces
            if meta["annotations"].get("kustomize.toolkit.fluxcd.io/prune") != "disabled"] == []


def test_forward_auth_always_has_the_sign_in_address():
    # Without components/shared-sign-in the Middleware has no address and its route breaks.
    [namespace] = [row["metadata"]["namespace"] for row in flux_rows()
                   if row["kind"] == "HelmRelease" and row["metadata"]["name"] == "oauth2-proxy"]
    expected = f"http://oauth2-proxy.{namespace}.svc.cluster.local/"
    addresses = {f"{row['metadata']['namespace']}/{row['metadata']['name']}":
                 row["spec"]["forwardAuth"].get("address")
                 for row in flux_rows() if row["kind"] == "Middleware" and "forwardAuth" in row["spec"]}
    assert len(addresses) >= 6
    assert {name: address for name, address in addresses.items() if address != expected} == {}


def test_ghcr_pull_secret_is_in_each_namespace_that_uses_it():
    consumers = set()
    secrets = set()
    for row in flux_rows():
        kind, meta = row["kind"], row["metadata"]
        if kind == "Deployment":
            refs = row["spec"]["template"]["spec"].get("imagePullSecrets", [])
            if any(ref["name"] == "ghcr-pull" for ref in refs):
                consumers.add(meta["namespace"])
        if kind == "ImageRepository" and row["spec"].get("secretRef", {}).get("name") == "ghcr-pull":
            consumers.add(meta["namespace"])
        if kind == "ExternalSecret" and meta["name"] == "ghcr-pull":
            assert row["spec"]["target"]["template"]["type"] == "kubernetes.io/dockerconfigjson"
            secrets.add(meta["namespace"])
    assert consumers
    assert secrets == consumers
