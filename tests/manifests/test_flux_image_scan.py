"""A build that pushed a release image has Flux scan for it, and can ask Flux for nothing else."""

from pathlib import Path
import re

import pytest
import yaml

import test_ai_box as ai_box
from flux_build import rendered

ROOT = Path(__file__).resolve().parents[2]
# Tahta's and codeview's Jenkinsfiles, in their own repositories, use the library (test_jenkins_library.py).
JENKINSFILES = {"claude-browser": "Jenkinsfile", "watchparty": "apps/production/watchparty/Jenkinsfile"}
IMAGES = {"tahta", "codeview", *JENKINSFILES}


def named(kind):
    return {row["metadata"]["name"]: row for row in rendered("apps/production/jenkins") if row["kind"] == kind}


def test_each_receiver_scans_only_its_own_image():
    receivers = named("Receiver")
    assert set(receivers) == IMAGES
    for name, row in receivers.items():
        assert row["metadata"]["namespace"] == "jenkins"
        assert row["spec"] == {
            "type": "generic", "secretRef": {"name": "flux-image-scan"},
            "resources": [{"apiVersion": "image.toolkit.fluxcd.io/v1", "kind": "ImageRepository",
                           "name": name, "namespace": "flux-system"}]}
    sources = yaml.safe_load_all((ROOT / "infrastructure/image-update-automation/sources.yaml").read_text(encoding="utf-8"))
    images = {row["metadata"]["name"]: row["spec"]["image"] for row in sources}
    assert {name: images[name] for name in IMAGES} == {name: f"ghcr.io/barissekerciler/{name}" for name in IMAGES}


def test_the_secret_holds_the_address_flux_gives_each_receiver():
    data = named("ExternalSecret")["flux-image-scan"]["spec"]["target"]["template"]["data"]
    assert set(data) == {"token", *IMAGES}
    for name in IMAGES:
        # Flux: /hook/ and the SHA-256 of token, name and namespace.
        path = '{{ printf "%s' + name + 'jenkins" .password | sha256sum }}'
        assert data[name] == f'url = "http://webhook-receiver.flux-system.svc.cluster.local/hook/{path}"\n'


def test_build_pods_reach_flux_only_at_the_webhook_receiver():
    # The whole list: a wider rule would open Flux's other ports without naming flux-system.
    assert named("NetworkPolicy")["jenkins-agents"]["spec"]["egress"] == [
        ai_box.INTERNET,
        ai_box.DNS,
        {"to": [{"podSelector": {"matchLabels": {"app.kubernetes.io/component": "jenkins-controller"}}}],
         "ports": [{"protocol": "TCP", "port": 8080}, {"protocol": "TCP", "port": 50000}]},
        {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "flux-system"}},
                 "podSelector": {"matchLabels": {"app": "notification-controller"}}}],
         "ports": [{"protocol": "TCP", "port": 9292}]}]


@pytest.mark.parametrize("image, path", JENKINSFILES.items())
def test_the_push_container_asks_after_the_push(image, path):
    text = (ROOT / path).read_text(encoding="utf-8")
    assert f"IMAGE = 'ghcr.io/barissekerciler/{image}'" in text
    [pod] = [pod for pod in map(yaml.safe_load, re.findall(r"yaml '''\n(.*?)'''", text, re.S))
             if "volumes" in pod["spec"]]
    [volume] = [row for row in pod["spec"]["volumes"] if row["name"] == "flux-scan"]
    # Its own address only, and a pod starts without the Secret.
    assert volume["secret"] == {"secretName": "flux-image-scan", "optional": True,
                                "items": [{"key": image, "path": "curl.conf"}]}
    assert [row["name"] for row in pod["spec"]["containers"]
            if "flux-scan" in {mount["name"] for mount in row.get("volumeMounts", [])}] == ["push"]
    # A failed push ends the build first; a failed request leaves it unstable,
    # and an abort still aborts.
    push, request = text.index("skopeo copy"), text.index("curl --config /flux-scan/curl.conf")
    handler = text.index("catchError(buildResult: 'UNSTABLE', stageResult: 'FAILURE', catchInterruptions: false")
    assert push < handler < request
    assert "--max-time" in text[request:] and "--retry-max-time" in text[request:]
