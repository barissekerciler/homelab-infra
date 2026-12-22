"""Agent Sandbox: the manifests and the image are one release, and no CRD is ever pruned."""

from pathlib import Path
import re

import yaml


SYNC = Path(__file__).resolve().parents[2] / "infrastructure/agent-sandbox/sync.yaml"


def one(kind):
    [row] = [row for row in yaml.safe_load_all(SYNC.read_text(encoding="utf-8")) if row["kind"] == kind]
    return row["spec"]


def test_the_manifests_and_the_image_are_the_same_release():
    # Image automation writes both from one policy; an edit by hand must too.
    [image] = one("Kustomization")["images"]
    assert one("GitRepository")["ref"] == {"tag": image["newTag"]}
    assert re.fullmatch(r"v1\.\d+\.\d+", image["newTag"])
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", image["digest"])
    markers = re.findall(r'"flux-system:agent-sandbox-controller:(\w+)"', SYNC.read_text(encoding="utf-8"))
    assert markers == ["tag", "tag", "digest"]


def test_the_crds_outlive_the_kustomization():
    # Pruning a CRD deletes every sandbox in the cluster.
    [patch] = [yaml.safe_load(row["patch"]) for row in one("Kustomization")["patches"]
               if row.get("target") == {"kind": "CustomResourceDefinition"}]
    assert patch["metadata"]["annotations"] == {"kustomize.toolkit.fluxcd.io/prune": "disabled"}
