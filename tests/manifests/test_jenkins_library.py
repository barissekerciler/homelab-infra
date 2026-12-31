"""The shared Jenkins library: main's version only, and no credentials beside the code it builds."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ROOT / "jenkins/library"
POD = (LIBRARY / "resources/build-pod.yaml").read_text(encoding="utf-8")
PIPELINE = (LIBRARY / "vars/imagePipeline.groovy").read_text(encoding="utf-8")


def containers():
    return {row["name"]: row for row in yaml.safe_load(POD)["spec"]["containers"]}


def test_jenkins_loads_only_the_version_on_main():
    jcasc = yaml.safe_load((ROOT / "apps/production/jenkins/jcasc.yaml").read_text(encoding="utf-8"))
    [library] = jcasc["unclassified"]["globalLibraries"]["libraries"]
    assert library["name"] == "homelab" and library["defaultVersion"] == "main"
    # It runs outside Jenkins' sandbox: a Jenkinsfile must not pick another version.
    assert library["allowVersionOverride"] is False
    source = library["retriever"]["modernSCM"]
    assert (ROOT / source["libraryPath"]).resolve() == LIBRARY
    assert source["scm"]["gitSource"]["remote"] == "https://github.com/barissekerciler/homelab-infra.git"


def test_only_the_push_container_holds_credentials():
    spec = yaml.safe_load(POD)["spec"]
    assert spec["automountServiceAccountToken"] is False and "serviceAccountName" not in spec
    secrets = {row["name"] for row in spec["volumes"] if "secret" in row}
    assert secrets == {"registry-auth", "flux-scan"}
    holders = {name for name, row in containers().items()
               if secrets & {mount["name"] for mount in row.get("volumeMounts", [])}}
    assert holders == {"push"}
    assert {"registry-auth": "/auth", "flux-scan": "/flux-scan"} == {
        mount["name"]: mount["mountPath"] for mount in containers()["push"]["volumeMounts"] if mount["readOnly"]}


def test_the_pod_scans_for_its_own_image_and_starts_without_the_secret():
    [volume] = [row for row in yaml.safe_load(POD)["spec"]["volumes"] if row["name"] == "flux-scan"]
    assert volume["secret"] == {"secretName": "flux-image-scan", "optional": True,
                                "items": [{"key": "IMAGE_NAME", "path": "curl.conf"}]}
    build_pod = (LIBRARY / "vars/buildPod.groovy").read_text(encoding="utf-8")
    assert "libraryResource('build-pod.yaml').replace('IMAGE_NAME', image)" in build_pod
    assert "yaml buildPod(project.image, project.containers)" in PIPELINE


def test_the_images_are_pinned():
    for name in ("buildkit", "push"):
        assert re.fullmatch(r"\S+:v[\d.]+(-rootless)?@sha256:[0-9a-f]{64}", containers()[name]["image"])


def test_a_repositorys_containers_fit_at_the_end():
    # buildPod.groovy indents them by four.
    assert POD.endswith("\n") and list(yaml.safe_load(POD)["spec"])[-1] == "containers"
    spec = yaml.safe_load(POD + "    - name: tests\n      image: debian\n")["spec"]
    assert [row["name"] for row in spec["containers"]] == ["jnlp", "buildkit", "push", "tests"]


def test_the_image_is_pushed_after_the_checks_and_flux_asked_after_the_push():
    steps = ['--opt "target=${CHECK}"', "sh project.test.script", 'skopeo copy "oci-archive:${WORKSPACE}/image.tar"',
             "catchError(buildResult: 'UNSTABLE', stageResult: 'FAILURE', catchInterruptions: false",
             "curl --config /flux-scan/curl.conf"]
    assert all(PIPELINE.count(step) == 1 for step in steps)
    places = [PIPELINE.index(step) for step in steps]
    assert places == sorted(places)
    assert "--max-time" in PIPELINE[places[-1]:] and "--retry-max-time" in PIPELINE[places[-1]:]


def test_only_these_stages_are_ever_skipped():
    # A stage runs always unless it is listed here.
    assert dict(re.findall(r"stage\('([^']+)'\) \{\n\s*when \{ (.*) \}\n", PIPELINE)) == {
        # main found the pull request's image, which passed the checks.
        "Build and test": "environment name: 'REUSED', value: 'false'",
        "Dependencies": "environment name: 'CACHED', value: 'false'",
        # Without "test" the checks are in the Dockerfile; an empty one is refused.
        "Test": "expression { project.test }",
        "Flux scan": "branch 'main'"}
    assert PIPELINE.count("when {") == 4
    assert "project.containsKey('test') && !(project.test?.container && project.test?.script)" in PIPELINE
