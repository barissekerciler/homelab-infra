"""Every workload's requests follow its own usage (VPA + Goldilocks).

Goldilocks creates a VPA for each Deployment, StatefulSet and DaemonSet; the
namespace's annotation decides whether VPA applies it. The namespace-defaults
component sets it on every rendered Namespace, so none silently keeps its
hand-sized requests.
"""
import json

import pytest

from flux_build import PATHS, rendered

MODE = "goldilocks.fairwinds.com/vpa-update-mode"
POLICY = "goldilocks.fairwinds.com/vpa-resource-policy"
# Namespaces where VPA only recommends: VPA itself, and the sandboxes, whose
# LimitRange keeps memory request = limit on purpose.
RECOMMEND_ONLY = {"vpa", "grok-bot", "t3-code-agents"}


def namespaces():
    found = {row["metadata"]["name"]: row for path in PATHS for row in rendered(path)
             if row["kind"] == "Namespace"}
    assert "cert-manager" in found and "media" in found, PATHS
    return found


@pytest.mark.parametrize("name", sorted(namespaces()))
def test_namespace_sets_the_vpa_mode(name):
    annotations = namespaces()[name]["metadata"].get("annotations") or {}
    assert MODE in annotations, f"Namespace {name} needs the {MODE} annotation"
    if name in RECOMMEND_ONLY:
        assert annotations[MODE] == "off"
        return
    assert annotations[MODE] == "Initial"
    # VPA sets requests only; limits stay as written in Git, with a floor for tiny pods.
    [policy] = json.loads(annotations[POLICY])["containerPolicies"]
    assert policy == {"containerName": "*", "controlledValues": "RequestsOnly",
                      "minAllowed": {"cpu": "10m", "memory": "32Mi"}}


def test_flux_never_prunes_a_namespace():
    # Deleting a Namespace deletes its claims.
    for name, row in namespaces().items():
        annotations = row["metadata"].get("annotations") or {}
        assert annotations.get("kustomize.toolkit.fluxcd.io/prune") == "disabled", name


def release(name, namespace):
    [row] = [row for row in rendered("infrastructure") if row["kind"] == "HelmRelease"
             and row["metadata"]["name"] == name and row["metadata"]["namespace"] == namespace]
    return row["spec"]["values"]


def test_recommender_keeps_small_floors():
    args = release("vpa", "vpa")["recommender"]["extraArgs"]
    # VPA's defaults (25m and 250 MB per pod) would raise most pods here.
    assert "--pod-recommendation-min-cpu-millicores=10" in args
    assert "--pod-recommendation-min-memory-mb=32" in args
    # History lives in VerticalPodAutoscalerCheckpoints, which survive restarts.
    assert not any(arg.startswith("--storage=") for arg in args)


def test_goldilocks_covers_every_namespace_behind_sign_in():
    values = release("goldilocks", "goldilocks")
    flags = values["controller"]["flags"]
    assert flags["on-by-default"] is True
    # Only the system namespaces and VPA itself.
    assert set(flags["exclude-namespaces"].split(",")) == {
        "kube-system", "kube-public", "kube-node-lease", "default", "flux-system", "vpa"}
    ingress = values["dashboard"]["ingress"]
    assert ingress["annotations"]["traefik.ingress.kubernetes.io/router.middlewares"] == \
        "goldilocks-goldilocks-auth@kubernetescrd"
