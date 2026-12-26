"""homelab-infra's and the tenant's checks run on Jenkins: never for forks, without cluster access."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
JENKINSFILE = (ROOT / "Jenkinsfile").read_text(encoding="utf-8")


def job_scripts():
    """Every job, by name; all are multibranch."""
    jcasc = yaml.safe_load((ROOT / "apps/production/jenkins/jcasc.yaml").read_text(encoding="utf-8"))
    matches = [(re.search(r"multibranchPipelineJob\('([^']+)'\)", job["script"]), job["script"])
               for job in jcasc["jobs"]]
    return {match.group(1): script for match, script in matches}


def pods():
    """The agent pods: the checks' and, on main, the image build's."""
    checks, image = re.findall(r"yaml '''\n(.*?)'''", JENKINSFILE, re.S)
    return yaml.safe_load(checks), yaml.safe_load(image)


def test_each_job_builds_its_own_repository_and_never_a_fork():
    scripts = job_scripts()
    # Each repository's owner has its own GitHub App.
    sources = {"homelab-infra": ("homelab-infra", "github-app"),
               "homelab-private": ("homelab-private", "github-app-org"),
               "tahta": ("tahta", "github-app"),
               "codeview": ("codeview", "github-app")}
    # WatchParty's Jenkinsfile lives in this repository, on main only.
    assert set(scripts) == {*sources, "watchparty"}
    assert "includes('main')" in scripts["watchparty"]
    for name, (repository, credentials) in sources.items():
        script = scripts[name]
        assert f"repository('{repository}')" in script
        assert f"credentialsId('{credentials}')" in script
        assert "scriptPath('Jenkinsfile')" in script
        assert "gitHubPullRequestDiscovery" in script
    for script in scripts.values():
        # A fork's Jenkinsfile would run in the cluster.
        assert "gitHubForkDiscovery" not in script and "ForkPullRequestDiscovery" not in script


def test_merged_branches_of_tahta_and_codeview_do_not_build_beside_main():
    scripts = job_scripts()
    for name in ("tahta", "codeview"):
        assert "includes('main PR-*')" in scripts[name]


def test_jenkins_has_the_job_dsl_plugin():
    release = yaml.safe_load((ROOT / "apps/production/jenkins/release.yaml").read_text(encoding="utf-8"))
    plugins = release["spec"]["values"]["controller"]["additionalPlugins"]
    assert "job-dsl" in plugins


def test_the_pods_have_no_cluster_access():
    checks, image = (pod["spec"] for pod in pods())
    for spec in (checks, image):
        assert spec["automountServiceAccountToken"] is False
        assert "serviceAccountName" not in spec
    assert checks["securityContext"]["runAsNonRoot"] is True