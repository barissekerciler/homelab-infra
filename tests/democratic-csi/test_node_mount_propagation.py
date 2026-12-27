"""democratic-csi's node sidecars receive the host's unmounts.

The chart mounts the kubelet directory into the node pod's driver-registrar
and cleanup containers without mount propagation, so each keeps a private
copy of every volume that was mounted when the pod started. Unstaging such a
volume then unmounts only the host's copy: ext4 stays alive and unflushed, and
the iSCSI logout removes the disk from under it. Each HelmRelease patches both
mounts to HostToContainer. This test applies a release's post-renderer patches
to the two containers as the chart (0.15.1) renders them.
"""

from pathlib import Path
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2] / "infrastructure" / "democratic-csi"

# templates/node.yaml
CHART_CONTAINERS = [
    {
        "name": "driver-registrar",
        "volumeMounts": [
            {"mountPath": "/csi-data", "name": "socket-dir"},
            {"name": "registration-dir", "mountPath": "/registration"},
            {"name": "kubelet-dir", "mountPath": "/var/lib/kubelet"},
        ],
    },
    {
        "name": "cleanup",
        "volumeMounts": [
            {"name": "plugins-dir", "mountPath": "/plugins"},
            {"name": "registration-dir", "mountPath": "/registration"},
        ],
    },
]
FOLLOW_HOST = {("driver-registrar", "/var/lib/kubelet"), ("cleanup", "/plugins")}


def post_render(driver, tmp_path):
    build = subprocess.run(["kustomize", "build", str(ROOT / driver)], capture_output=True, text=True,
                           encoding="utf-8", check=True)
    [release] = [row for row in yaml.safe_load_all(build.stdout) if row["kind"] == "HelmRelease"]
    patches = [
        patch
        for renderer in release["spec"].get("postRenderers", [])
        for patch in renderer.get("kustomize", {}).get("patches", [])
    ]
    labels = {"app": "node"}
    daemonset = {
        "apiVersion": "apps/v1",
        "kind": "DaemonSet",
        "metadata": {"name": f"democratic-csi-{driver}-node", "namespace": f"democratic-csi-{driver}"},
        "spec": {
            "selector": {"matchLabels": labels},
            "template": {
                "metadata": {"labels": labels},
                "spec": {"containers": [dict(c, image="chart") for c in CHART_CONTAINERS]},
            },
        },
    }
    (tmp_path / "daemonset.yaml").write_text(yaml.safe_dump(daemonset), encoding="utf-8", newline="\n")
    (tmp_path / "kustomization.yaml").write_text(
        yaml.safe_dump({"resources": ["daemonset.yaml"], "patches": patches}), encoding="utf-8", newline="\n")
    result = subprocess.run(["kustomize", "build", str(tmp_path)], capture_output=True, text=True,
                            encoding="utf-8", check=True)
    rendered = yaml.safe_load(result.stdout)
    return {
        (container["name"], mount["mountPath"]): mount
        for container in rendered["spec"]["template"]["spec"]["containers"]
        for mount in container["volumeMounts"]
    }


@pytest.mark.parametrize("driver", ["iscsi", "nfs"])
def test_node_sidecars_receive_the_hosts_unmounts(driver, tmp_path):
    mounts = post_render(driver, tmp_path)
    assert {key: mounts[key].get("mountPropagation") for key in FOLLOW_HOST} == {
        key: "HostToContainer" for key in FOLLOW_HOST
    }
    assert {key: mount["name"] for key, mount in mounts.items()} == {
        (container["name"], mount["mountPath"]): mount["name"]
        for container in CHART_CONTAINERS
        for mount in container["volumeMounts"]
    }
