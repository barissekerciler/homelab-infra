"""No workload is pinned to a node, so another node can run it when its node is down."""

from pathlib import Path

import yaml

from flux_build import PATHS, rendered

ROOT = Path(__file__).resolve().parents[2]
WORKLOAD_KINDS = {"Deployment", "StatefulSet", "Job", "CronJob", "Sandbox"}
# AdGuard answers DNS on homelab's LAN address with hostNetwork.
ALLOWED = {
    "adguard/adguardhome": "homelab",
}


def pod_spec(row):
    if row["kind"] == "CronJob":
        return row["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    return row["spec"]["podTemplate" if row["kind"] == "Sandbox" else "template"]["spec"]


def pinned_node(spec):
    """The node a pod spec requires, or None."""
    if spec.get("nodeName"):
        return spec["nodeName"]
    if "kubernetes.io/hostname" in (spec.get("nodeSelector") or {}):
        return spec["nodeSelector"]["kubernetes.io/hostname"]
    required = (spec.get("affinity") or {}).get("nodeAffinity", {}).get(
        "requiredDuringSchedulingIgnoredDuringExecution", {})
    for term in required.get("nodeSelectorTerms", []):
        for expression in term.get("matchExpressions", []) + term.get("matchFields", []):
            if expression["key"] in ("kubernetes.io/hostname", "metadata.name"):
                return ",".join(expression.get("values", []))
    return None


def workloads():
    for path in PATHS:
        for row in rendered(path):
            if row["kind"] in WORKLOAD_KINDS:
                yield f'{row["metadata"].get("namespace", "")}/{row["metadata"]["name"]}', pod_spec(row)


def test_only_the_listed_workloads_name_a_node():
    pins = {name: pinned_node(spec) for name, spec in workloads() if pinned_node(spec)}
    assert pins == ALLOWED


def test_no_persistent_volume_is_tied_to_a_node():
    for path in PATHS:
        for row in rendered(path):
            if row["kind"] == "PersistentVolume":
                assert not row["spec"].get("nodeAffinity"), row["metadata"]["name"]


def keys(value):
    """Every key at any depth of a release's values."""
    if isinstance(value, dict):
        yield from value
        value = value.values()
    elif not isinstance(value, list):
        return
    for item in value:
        yield from keys(item)


def test_helm_releases_name_no_node():
    releases = [row for path in PATHS for row in rendered(path) if row["kind"] == "HelmRelease"]
    assert releases
    for release in releases:
        values = release["spec"].get("values") or {}
        # deschedulerPolicy.nodeSelector filters which nodes descheduler
        # balances (skipping tainted dedicated nodes), not where its pod runs.
        if release["metadata"]["name"] == "descheduler":
            values = {k: ({pk: pv for pk, pv in v.items() if pk != "nodeSelector"}
                          if k == "deschedulerPolicy" else v)
                      for k, v in values.items()}
        found = {"nodeName", "nodeSelector", "nodeAffinity", "podAffinity"} & set(keys(values))
        assert not found, release["metadata"]["name"]


def test_no_workload_prefers_a_node():
    # The scheduler places them by their requests alone.
    for name, spec in workloads():
        if name in ALLOWED:
            continue
        assert "nodeAffinity" not in (spec.get("affinity") or {}), name


def test_a_tainted_node_gets_the_daemonsets_it_needs():
    # homelab4's node patch (private tenant repository) taints it NoSchedule.
    # A pod there still mounts volumes and may ask for the iGPU.
    any_taint = [{"operator": "Exists"}]
    releases = {row["metadata"]["name"]: row for row in rendered("infrastructure/democratic-csi")
                if row["kind"] == "HelmRelease"}
    for driver in ("democratic-csi-iscsi", "democratic-csi-nfs"):
        values = releases[driver]["spec"]["values"]
        assert values["node"]["tolerations"] == any_taint, driver
        # The controllers are ordinary pods: the scheduler keeps them off it.
        assert "tolerations" not in values["controller"], driver
    [plugin] = [row for row in rendered("infrastructure")
                if row["kind"] == "DaemonSet" and row["metadata"]["name"] == "intel-gpu-plugin"]
    assert plugin["spec"]["template"]["spec"]["tolerations"] == any_taint


def test_traefik_answers_on_every_control_plane():
    values = yaml.safe_load((ROOT / "infrastructure/traefik/release.yaml").read_text())["spec"]["values"]
    # Talos has no ServiceLB: one pod per node holds the public ports as hostPorts.
    assert values["deployment"]["kind"] == "DaemonSet"
    # homelab4 is tainted and answers no ingress traffic: AdGuard's wildcard
    # lists the control planes only.
    assert "tolerations" not in values
    # No NodePorts: chart 42 reads the type from service.spec and ignores
    # service.type (it then makes a LoadBalancer).
    assert values["service"]["spec"]["type"] == "ClusterIP"
    assert "type" not in values["service"]
    assert {name: port.get("hostPort") for name, port in values["ports"].items()} == {
        "web": 80, "websecure": 443, "submissions": 465, "imaps": 993}
